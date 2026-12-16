#!/usr/bin/env python3
"""Оркестратор мультиагентного модуля /opt/usb-ai.

Запускается systemd-сервисом usb-ai-orchestrator.service от root при старте системы:
  1) вызывает profiler.py -> /run/hw_profile.json;
  2) выбирает режим по объёму ОЗУ:
       < 4096 МБ        -> fallback_rules (llama-server не запускается)
       4096..8191 МБ    -> llm_local, компактная модель (1.5B/3B), ctx 4096
       >= 8192 МБ       -> llm_local, 7B (если есть в models/), иначе компактная
  3) проверяет совместимость CPU (AVX2) с релизным бинарником llama-server;
  4) запускает и supervises llama-server (OpenAI API на 127.0.0.1:8080/v1);
  5) пишет режим и статус в /run/ai_mode.json;
  6) при падении llama-server не уходит в бесконечный рестарт, а переключается
     в fallback_rules с записью причины.
"""
from __future__ import annotations

import glob
import json
import os
import pwd
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path("/opt/usb-ai")
MODELS_DIR = BASE / "models"
BIN_DIR = BASE / "bin"
LLAMA_SERVER = BIN_DIR / "llama-server"
HW_PROFILE = Path("/run/hw_profile.json")
AI_MODE = Path("/run/ai_mode.json")
REPORT = Path("/run/sysadmin_report.json")
RUN_DIR = Path("/run/usb-ai")
ORCH_LOG = RUN_DIR / "orchestrator.log"
LLAMA_LOG = RUN_DIR / "llama-server.log"

HOST = "127.0.0.1"
PORT = 8080
CONTEXT_SIZE = 4096
READY_TIMEOUT_S = 150.0
USER_NAME = "user"

STOP = False
STARTED_AT = datetime.now().astimezone().isoformat(timespec="seconds")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg: str) -> None:
    line = f"[{now_iso()}] {msg}"
    print(line, flush=True)
    try:
        with open(ORCH_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def user_ids() -> tuple[int, int] | None:
    try:
        pw = pwd.getpwnam(USER_NAME)
        return pw.pw_uid, pw.pw_gid
    except KeyError:
        return None


def chown_user(path: Path) -> None:
    ids = user_ids()
    if ids:
        try:
            os.chown(path, ids[0], ids[1])
        except OSError:
            pass


def setup_run_dir() -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    chown_user(RUN_DIR)
    try:
        os.chmod(RUN_DIR, 0o755)
    except OSError:
        pass


def atomic_write_json(path: Path, data: dict, owner_user: bool = False, mode: int = 0o644) -> None:
    tmp = path.parent / f".{path.name}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.chmod(tmp, mode)
    if owner_user:
        chown_user(tmp)
    os.replace(tmp, path)


def ensure_user_writable_file(path: Path, default: dict | None = None) -> None:
    """Создаёт файл от root и отдаёт его user, чтобы агент №2 мог писать без root."""
    if not path.exists() and default is not None:
        try:
            atomic_write_json(path, default, owner_user=True, mode=0o644)
            return
        except OSError as exc:
            log(f"WARN: не удалось создать {path}: {exc}")
    try:
        ids = user_ids()
        if ids:
            os.chown(path, ids[0], ids[1])
        os.chmod(path, 0o644)
    except OSError as exc:
        log(f"WARN: не удалось выставить права на {path}: {exc}")


def read_cpu_flags() -> set[str]:
    flags: set[str] = set()
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("flags"):
                    flags = set(line.split(":", 1)[1].split())
                    break
    except OSError:
        pass
    return flags


def cpu_compat() -> dict:
    flags = read_cpu_flags()
    required = {"avx2", "f16c", "fma"}
    missing = sorted(required - flags)
    return {
        "architecture": os.uname().machine,
        "required_flags": sorted(required),
        "present_flags": sorted(required & flags),
        "missing_flags": missing,
        "supported": (os.uname().machine == "x86_64") and not missing,
    }


def find_models() -> tuple[Path | None, Path | None]:
    compact = None
    heavy = None
    found = sorted(MODELS_DIR.glob("*.gguf")) if MODELS_DIR.is_dir() else []
    for path in found:
        if not path.is_file() or path.stat().st_size < 10 * 1024 * 1024:
            continue
        name = path.name.lower()
        if re.search(r"(^|[^0-9])(7b|8b)([^0-9]|$)", name):
            heavy = heavy or path
        else:
            compact = compact or path
    return compact, heavy


def model_label(path: Path) -> str:
    label = path.name
    for suffix in (".gguf",):
        if label.lower().endswith(suffix):
            label = label[: -len(suffix)]
    return label


def model_class(path: Path) -> str:
    name = path.name.lower()
    if re.search(r"(^|[^0-9])(7b|8b)([^0-9]|$)", name):
        return "7B"
    if re.search(r"(^|[^0-9])3b([^0-9]|$)", name):
        return "3B"
    if re.search(r"(1[._]5b)", name):
        return "1.5B"
    return "compact"


def http_health_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def tail_file(path: Path, max_lines: int = 25) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except OSError:
        return ""


def base_mode_doc(profile: dict, mode: str, reason: str,
                  model: Path | None = None, server_status: str = "stopped",
                  detail: str = "", cpu: dict | None = None,
                  fallback_from: str | None = None) -> dict:
    doc = {
        "mode": mode,
        "mode_label": ("Локальная LLM (llama.cpp)" if mode == "llm_local"
                       else "Fallback: детерминированные правила"),
        "ram_mb": profile.get("ram_mb"),
        "model": model_label(model) if model else None,
        "model_class": model_class(model) if model else None,
        "model_path": str(model) if model else None,
        "context_size": CONTEXT_SIZE if mode == "llm_local" else None,
        "llama_server": {
            "status": server_status,
            "url": f"http://{HOST}:{PORT}/v1",
            "health_url": f"http://{HOST}:{PORT}/health",
            "pid": None,
            "exit_code": None,
            "detail": detail,
        },
        "cpu_compat": cpu or {},
        "reason": reason,
        "started_at": STARTED_AT,
        "updated_at": now_iso(),
    }
    if fallback_from:
        doc["fallback_from"] = fallback_from
    return doc


def write_mode(doc: dict) -> None:
    doc["updated_at"] = now_iso()
    atomic_write_json(AI_MODE, doc, owner_user=False, mode=0o644)


def start_llama_server(model: Path, alias: str, threads: int) -> tuple[subprocess.Popen | None, str]:
    if not LLAMA_SERVER.exists():
        return None, f"бинарник {LLAMA_SERVER} не найден"
    if not os.access(LLAMA_SERVER, os.X_OK):
        return None, f"бинарник {LLAMA_SERVER} не исполняемый"
    env = os.environ.copy()
    ld = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = f"{BIN_DIR}:{ld}" if ld else str(BIN_DIR)
    env["HF_HUB_OFFLINE"] = "1"
    cmd = [
        str(LLAMA_SERVER),
        "-m", str(model),
        "--host", HOST,
        "--port", str(PORT),
        "-c", str(CONTEXT_SIZE),
        "--jinja",
        "--alias", alias,
        "--no-webui",
        "-ngl", "0",
        "-t", str(threads),
    ]
    log("Запуск llama-server: " + " ".join(cmd))
    try:
        logf = open(LLAMA_LOG, "ab", buffering=0)
        chown_user(LLAMA_LOG)
    except OSError as exc:
        return None, f"не удалось открыть лог {LLAMA_LOG}: {exc}"
    ids = user_ids()

    def demote() -> None:
        if ids:
            os.setgid(ids[1])
            os.setuid(ids[0])

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(BASE),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=subprocess.STDOUT,
            preexec_fn=demote if ids else None,
        )
    except Exception as exc:
        return None, f"ошибка запуска llama-server: {exc}"
    return proc, ""


def stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass


def handle_stop(signum, frame) -> None:  # noqa: ARG001
    global STOP
    STOP = True


def main() -> int:
    global STOP
    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    setup_run_dir()
    log("=== usb-ai-orchestrator запуск ===")
    # Даём пользователю файлы, которые он должен обновлять/писать
    ensure_user_writable_file(REPORT, {"status": "pending", "generated_at": None,
                                        "decisions": [], "message": "Агент №2 ещё не отчитался"})
    if not HW_PROFILE.exists():
        ensure_user_writable_file(HW_PROFILE, {})

    # 1) Профилирование железа (root -> dmesg доступен)
    try:
        prof = subprocess.run(
            [sys.executable, str(BASE / "profiler.py"), "--output", str(HW_PROFILE)],
            capture_output=True, text=True, timeout=60,
        )
        log("profiler.py rc=%s out=%s err=%s" % (
            prof.returncode, (prof.stdout or "").strip()[:400], (prof.stderr or "").strip()[:400]))
    except Exception as exc:
        log(f"WARN: profiler.py не выполнился: {exc}")
    if not HW_PROFILE.exists():
        log("ERROR: /run/hw_profile.json отсутствует — аварийный профиль")
        atomic_write_json(HW_PROFILE, {"ram_mb": 0, "cpu": {}, "gpu": [], "missing_firmware": []})
    chown_user(HW_PROFILE)
    try:
        os.chmod(HW_PROFILE, 0o644)
    except OSError:
        pass
    try:
        profile = json.loads(HW_PROFILE.read_text(encoding="utf-8"))
    except Exception as exc:
        log(f"ERROR: не читается hw_profile.json: {exc}")
        profile = {"ram_mb": 0}

    ram_mb = int(profile.get("ram_mb") or 0)
    cpu = cpu_compat()
    compact, heavy = find_models()
    threads = max(1, min(4, os.cpu_count() or 2))
    log(f"RAM={ram_mb} МБ, CPU compat={cpu['supported']} missing={cpu['missing_flags']}, "
        f"compact={compact}, heavy={heavy}")

    mode_doc: dict
    if ram_mb < 4096:
        reason = (f"ОЗУ {ram_mb} МБ < 4096 МБ: llama-server не запускается, "
                  "режим fallback_rules (экономия памяти).")
        mode_doc = base_mode_doc(profile, "fallback_rules", reason,
                                 server_status="skipped", detail="RAM < 4096 MB", cpu=cpu)
        log(reason)
        write_mode(mode_doc)
        proc = None
    elif not cpu["supported"]:
        reason = (f"CPU не поддерживает необходимые инструкции ({', '.join(cpu['missing_flags']) or 'x86_64'}): "
                  "релизный llama-server может упасть с SIGILL — переключение в fallback_rules.")
        mode_doc = base_mode_doc(profile, "fallback_rules", reason,
                                 server_status="unsupported_cpu",
                                 detail="missing CPU flags: " + ", ".join(cpu["missing_flags"]), cpu=cpu)
        log(reason)
        write_mode(mode_doc)
        proc = None
    else:
        chosen = None
        if ram_mb >= 8192:
            if heavy is not None:
                chosen = heavy
                band = ">= 8192 МБ"
            elif compact is not None:
                chosen = compact
                band = ">= 8192 МБ (7B отсутствует — компактная)"
        else:
            band = "4096–8191 МБ"
            chosen = compact
        if chosen is None:
            reason = (f"ОЗУ {ram_mb} МБ: режим llm_local, но файл модели не найден в {MODELS_DIR} — "
                      "переключение в fallback_rules.")
            mode_doc = base_mode_doc(profile, "fallback_rules", reason,
                                     server_status="skipped", detail="model file not found", cpu=cpu)
            log(reason)
            write_mode(mode_doc)
            proc = None
        else:
            alias = model_label(chosen)
            reason = (f"ОЗУ {ram_mb} МБ ({band}): запускается {alias} "
                      f"(класс {model_class(chosen)}), контекст {CONTEXT_SIZE}.")
            mode_doc = base_mode_doc(profile, "llm_local", reason, model=chosen,
                                     server_status="starting", detail="loading model", cpu=cpu)
            write_mode(mode_doc)
            log(reason)
            proc, err = start_llama_server(chosen, alias, threads)
            if proc is None:
                reason = f"Не удалось запустить llama-server: {err}. Режим fallback_rules."
                log(reason)
                mode_doc = base_mode_doc(profile, "fallback_rules", reason, model=chosen,
                                         server_status="failed", detail=err, cpu=cpu,
                                         fallback_from="llm_local")
                write_mode(mode_doc)
            else:
                mode_doc["llama_server"]["pid"] = proc.pid
                mode_doc["threads"] = threads
                write_mode(mode_doc)
                deadline = time.monotonic() + READY_TIMEOUT_S
                ready = False
                while time.monotonic() < deadline and not STOP:
                    rc = proc.poll()
                    if rc is not None:
                        err_tail = tail_file(LLAMA_LOG)
                        reason = (f"llama-server завершился при загрузке (код {rc}). "
                                  "Переключение в fallback_rules без бесконечного рестарта.")
                        log(reason + " | " + err_tail[-600:])
                        mode_doc = base_mode_doc(profile, "fallback_rules", reason, model=chosen,
                                                 server_status="crashed",
                                                 detail=f"exit_code={rc}; {err_tail[-500:]}", cpu=cpu,
                                                 fallback_from="llm_local")
                        mode_doc["llama_server"]["exit_code"] = rc
                        write_mode(mode_doc)
                        proc = None
                        break
                    if http_health_ok(f"http://{HOST}:{PORT}/health"):
                        ready = True
                        break
                    time.sleep(1.0)
                if proc is not None and ready:
                    mode_doc["llama_server"]["status"] = "running"
                    mode_doc["llama_server"]["detail"] = "model loaded, OpenAI API ready"
                    mode_doc["llama_server"]["pid"] = proc.pid
                    write_mode(mode_doc)
                    log(f"llama-server готов (pid {proc.pid}), API http://{HOST}:{PORT}/v1")
                elif proc is not None and not ready and not STOP:
                    err_tail = tail_file(LLAMA_LOG)
                    stop_proc(proc)
                    reason = (f"llama-server не поднялся за {int(READY_TIMEOUT_S)} с — "
                              "переключение в fallback_rules.")
                    log(reason + " | " + err_tail[-600:])
                    mode_doc = base_mode_doc(profile, "fallback_rules", reason, model=chosen,
                                             server_status="failed", detail=err_tail[-500:], cpu=cpu,
                                             fallback_from="llm_local")
                    write_mode(mode_doc)
                    proc = None

    # 6) Супервизия: следим за llama-server; при падении — fallback_rules без рестарта
    while not STOP:
        if proc is not None:
            rc = proc.poll()
            if rc is not None:
                err_tail = tail_file(LLAMA_LOG)
                reason = (f"llama-server неожиданно завершился (код {rc}) — "
                          "переключение в fallback_rules без перезапуска.")
                log(reason + " | " + err_tail[-600:])
                fallback_doc = base_mode_doc(
                    profile, "fallback_rules", reason,
                    model=Path(mode_doc["model_path"]) if mode_doc.get("model_path") else None,
                    server_status="crashed", detail=f"exit_code={rc}; {err_tail[-500:]}",
                    cpu=cpu, fallback_from="llm_local",
                )
                fallback_doc["llama_server"]["exit_code"] = rc
                mode_doc = fallback_doc
                write_mode(mode_doc)
                proc = None
        time.sleep(2.0)

    log("Получен сигнал остановки, завершаем llama-server")
    stop_proc(proc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
