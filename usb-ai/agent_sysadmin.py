#!/usr/bin/env python3
"""Агент №2 — Системный адаптер (/opt/usb-ai/agent_sysadmin.py).

Запускается автоматически после входа пользователя в XFCE через
~/.config/autostart/usb-ai-sysadmin.desktop.

Читает /run/hw_profile.json и /run/ai_mode.json, работает только с жёстко
ограниченным белым списком безопасных инструментов:
  - set_xfce_compositor(enabled: bool)  — xfconf-query (xfwm4)
  - set_display_dpi(dpi: int)           — xfconf-query (xsettings /Xft/DPI)
  - set_power_profile(mode: str)        — узкий root-хелпер (PPD/cpufreq)
  - check_missing_firmware()            — dmesg через root-хелпер/профайлер

Если llama-server запущен (режим llm_local) — отправляет профиль в LLM с
описанием инструментов (OpenAI Function Calling), ждёт готовности сервера,
выполняет вызванные функции и логирует каждый шаг. В fallback_rules (<4 ГБ
ОЗУ) или при недоступности LLM — применяет те же функции по детерминированным
правилам. Результат сохраняется в /run/sysadmin_report.json.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

BASE = Path("/opt/usb-ai")
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
import profiler  # noqa: E402

HW_PROFILE = Path("/run/hw_profile.json")
AI_MODE = Path("/run/ai_mode.json")
REPORT = Path("/run/sysadmin_report.json")
RUN_DIR = Path("/run/usb-ai")
LOG_FILE = RUN_DIR / "sysadmin.log"
FIRMWARE_FILE = RUN_DIR / "firmware_issues.json"
ROOT_HELPER = "/opt/usb-ai/bin/usb-ai-root-helper"

LOCAL_BASE_URL = "http://127.0.0.1:8080/v1"
LOCAL_HEALTH_URL = "http://127.0.0.1:8080/health"
LLM_READY_TIMEOUT_S = 120.0
LLM_REQUEST_TIMEOUT_S = 300.0

ALLOWED_POWER_MODES = ("power-saver", "balanced", "performance")
MIN_DPI, MAX_DPI = 72, 240

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "set_xfce_compositor",
            "description": "Включает или отключает композитор XFCE (xfwm4 /general/use_compositing). Отключать для экономии ресурсов на слабом ПК.",
            "parameters": {
                "type": "object",
                "properties": {"enabled": {"type": "boolean", "description": "true — включить композитор, false — отключить"}},
                "required": ["enabled"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_display_dpi",
            "description": "Устанавливает DPI шрифтов XFCE через xfconf-query (xsettings /Xft/DPI). Допустимо 72..240.",
            "parameters": {
                "type": "object",
                "properties": {"dpi": {"type": "integer", "description": "Значение DPI, например 96, 110, 120, 144"}},
                "required": ["dpi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_power_profile",
            "description": "Настраивает энергосбережение/производительность: power-saver для ноутбука от батареи, balanced для средних ПК, performance для мощных ПК от сети.",
            "parameters": {
                "type": "object",
                "properties": {"mode": {"type": "string", "enum": list(ALLOWED_POWER_MODES)}},
                "required": ["mode"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_missing_firmware",
            "description": "Проверяет dmesg на сообщения об отсутствующих/незагруженных прошивках устройств.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]

SYSTEM_PROMPT = (
    "Ты — Агент №2 «Системный адаптер» в Linux-системе на загрузочной флешке. "
    "Проанализируй профиль ПК и ОБЯЗАТЕЛЬНО вызови нужные инструменты через tool calls; "
    "не заменяй вызовы инструментов текстом. Правила: "
    "1) set_power_profile: если есть батарея — 'power-saver'; иначе если ОЗУ < 8192 МБ — 'balanced'; иначе 'performance'. "
    "2) set_xfce_compositor: если ОЗУ < 4096 МБ или GPU виртуальный — false, иначе true. "
    "3) set_display_dpi: если разрешение экрана задано — 144 при ширине >= 2560, 120 при ширине >= 1920, иначе 96; если неизвестно — 96. "
    "4) check_missing_firmware вызови всегда. "
    "В content кратко (1-2 предложения) объясни причины."
)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg: str) -> None:
    line = f"[{now_iso()}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_report(report: dict) -> bool:
    """Пишет отчёт в /run/sysadmin_report.json (файл заранее создан root и отдан user)."""
    data = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    for attempt in range(5):
        try:
            with open(REPORT, "w", encoding="utf-8") as fh:
                fh.write(data)
            return True
        except OSError as exc:
            log(f"WARN: запись отчёта не удалась (попытка {attempt + 1}): {exc}")
            time.sleep(0.5)
    # запасной путь: через узкий root-хелпер не пишем (только whitelisted-команды);
    # пробуем /run/usb-ai/sysadmin_report.json
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        (RUN_DIR / "sysadmin_report.json").write_text(data, encoding="utf-8")
    except OSError:
        pass
    return False


def _cmd_env() -> dict:
    env = os.environ.copy()
    if not env.get("DBUS_SESSION_BUS_ADDRESS") and Path(f"/run/user/{os.getuid()}/bus").exists():
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path=/run/user/{os.getuid()}/bus"
    return env


def _run(cmd: list[str], timeout: float = 15.0, env: dict | None = None) -> dict:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=env or _cmd_env())
        return {
            "returncode": p.returncode,
            "stdout": (p.stdout or "").strip(),
            "stderr": (p.stderr or "").strip(),
        }
    except FileNotFoundError:
        return {"returncode": 127, "stdout": "", "stderr": f"команда не найдена: {cmd[0]}"}
    except subprocess.TimeoutExpired:
        return {"returncode": 124, "stdout": "", "stderr": f"таймаут {timeout} с: {' '.join(cmd)}"}
    except Exception as exc:
        return {"returncode": -1, "stdout": "", "stderr": str(exc)}


def _xfconf_bin() -> str:
    return shutil.which("xfconf-query") or "/usr/bin/xfconf-query"


def _have_display() -> bool:
    return bool(os.environ.get("DISPLAY"))


# ----------------------------- whitelisted tools -----------------------------

def set_xfce_compositor(enabled: bool) -> dict:
    if not isinstance(enabled, bool):
        return {"ok": False, "error": "enabled должен быть bool"}
    if not _have_display():
        return {"ok": False, "error": "DISPLAY недоступен (инструмент работает только в графической сессии XFCE)"}
    xf = _xfconf_bin()
    channel, prop = "xfwm4", "/general/use_compositing"
    val = "true" if enabled else "false"
    res = _run([xf, "-c", channel, "-p", prop, "-s", val])
    if res["returncode"] != 0:
        res = _run([xf, "-c", channel, "-p", prop, "-n", "-t", "bool", "-s", val])
    verify = _run([xf, "-c", channel, "-p", prop])
    verified_value = verify["stdout"].strip() if verify["returncode"] == 0 else None
    ok = res["returncode"] == 0 and verified_value in ("true", "false") and (
        (verified_value == "true") == enabled
    )
    return {
        "ok": ok,
        "tool": "set_xfce_compositor",
        "arguments": {"enabled": enabled},
        "channel": channel,
        "property": prop,
        "verified_value": verified_value,
        "returncode": res["returncode"],
        "stdout": res["stdout"],
        "stderr": res["stderr"] or verify["stderr"],
    }


def set_display_dpi(dpi: int) -> dict:
    if isinstance(dpi, bool) or not isinstance(dpi, int):
        return {"ok": False, "error": "dpi должен быть целым числом"}
    if not (MIN_DPI <= dpi <= MAX_DPI):
        return {"ok": False, "error": f"dpi должен быть в диапазоне {MIN_DPI}..{MAX_DPI}"}
    if not _have_display():
        return {"ok": False, "error": "DISPLAY недоступен (инструмент работает только в графической сессии XFCE)"}
    xf = _xfconf_bin()
    channel, prop = "xsettings", "/Xft/DPI"
    # ВАЖНО: в xfconf (канал xsettings) /Xft/DPI хранится как ОБЫЧНОЕ целое DPI
    # (96, 120, 144, ... или -1 = авто). xfsettingsd сам умножает его на 1024
    # при передаче в Xft/XSettings (см. xfce4-settings: xfsettingsd/xsettings.c
    # и dialogs/appearance-settings/main.c). Умножать здесь на 1024 НЕЛЬЗЯ —
    # иначе шрифты и интерфейс раздуются в 1024 раза.
    value = dpi
    query = _run([xf, "-c", channel, "-p", prop])
    if query["returncode"] != 0:
        res = _run([xf, "-c", channel, "-p", prop, "-n", "-t", "int", "-s", str(value)])
    else:
        res = _run([xf, "-c", channel, "-p", prop, "-s", str(value)])
    verify = _run([xf, "-c", channel, "-p", prop])
    verified_raw = verify["stdout"].strip() if verify["returncode"] == 0 else None
    try:
        verified_dpi = int(verified_raw) if verified_raw is not None else None
    except ValueError:
        verified_dpi = None
    ok = res["returncode"] == 0 and verified_dpi == value
    return {
        "ok": ok,
        "tool": "set_display_dpi",
        "arguments": {"dpi": dpi},
        "channel": channel,
        "property": prop,
        "stored_value": value,
        "verified_dpi": verified_dpi,
        "returncode": res["returncode"],
        "stdout": res["stdout"],
        "stderr": res["stderr"] or verify["stderr"],
    }


def set_power_profile(mode: str) -> dict:
    if not isinstance(mode, str) or mode not in ALLOWED_POWER_MODES:
        return {"ok": False, "error": f"mode должен быть одним из {ALLOWED_POWER_MODES}"}
    res = _run(["sudo", "-n", ROOT_HELPER, "power-profile", mode], timeout=20)
    parsed = None
    out = res["stdout"]
    # хелпер печатает одну JSON-строку (иногда sudo может добавить служебные строки)
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                parsed = json.loads(line)
                break
            except Exception:
                pass
    ok = res["returncode"] == 0 and isinstance(parsed, dict) and bool(parsed.get("ok"))
    return {
        "ok": ok,
        "tool": "set_power_profile",
        "arguments": {"mode": mode},
        "helper_result": parsed,
        "returncode": res["returncode"],
        "stdout": out[-1500:],
        "stderr": res["stderr"][-1000:],
    }


def check_missing_firmware() -> dict:
    # 1) узкий root-хелпер: свежий dmesg от root (dmesg_restrict не мешает)
    if os.path.exists(ROOT_HELPER):
        res = _run(["sudo", "-n", ROOT_HELPER, "firmware-check"], timeout=15)
        for line in reversed(res["stdout"].splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    parsed = json.loads(line)
                    if parsed.get("ok"):
                        parsed["tool"] = "check_missing_firmware"
                        parsed["source"] = "root-helper: " + str(parsed.get("source"))
                        return parsed
                except Exception:
                    pass
    # 2) данные, собранные профайлером от root при старте
    cached = read_json(FIRMWARE_FILE, None)
    if isinstance(cached, dict):
        return {
            "ok": True,
            "tool": "check_missing_firmware",
            "count": int(cached.get("count", len(cached.get("entries", [])))),
            "missing": cached.get("entries", []),
            "source": f"root-profiler({cached.get('source', 'dmesg')}), собрано {cached.get('collected_at')}",
        }
    # 3) живой dmesg от пользователя (может быть запрещён dmesg_restrict)
    rc, out = profiler._run(["dmesg"], timeout=5)
    if rc == 0:
        issues = profiler.parse_firmware_errors(out)
        return {
            "ok": True,
            "tool": "check_missing_firmware",
            "count": len(issues),
            "missing": issues,
            "source": "dmesg (live, user)",
        }
    return {
        "ok": False,
        "tool": "check_missing_firmware",
        "count": 0,
        "missing": [],
        "source": "unavailable",
        "error": (out or "dmesg недоступен пользователю (dmesg_restrict) и нет сохранённых данных профайлера")[:300],
    }


TOOL_FUNCS = {
    "set_xfce_compositor": set_xfce_compositor,
    "set_display_dpi": set_display_dpi,
    "set_power_profile": set_power_profile,
    "check_missing_firmware": check_missing_firmware,
}


def execute_tool(name: str, arguments: dict) -> dict:
    """Единая точка вызова инструментов с валидацией аргументов по белому списку."""
    fn = TOOL_FUNCS.get(name)
    if fn is None:
        return {"ok": False, "error": f"инструмент '{name}' не входит в белый список"}
    if not isinstance(arguments, dict):
        return {"ok": False, "error": "аргументы должны быть JSON-объектом"}
    try:
        if name == "set_xfce_compositor":
            enabled = arguments.get("enabled")
            if isinstance(enabled, str):
                low = enabled.strip().lower()
                if low in ("true", "false"):
                    enabled = low == "true"
            return fn(enabled)
        if name == "set_display_dpi":
            dpi = arguments.get("dpi")
            if isinstance(dpi, str) and dpi.strip().isdigit():
                dpi = int(dpi.strip())
            if isinstance(dpi, float) and dpi.is_integer():
                dpi = int(dpi)
            return fn(dpi)
        if name == "set_power_profile":
            return fn(arguments.get("mode"))
        if name == "check_missing_firmware":
            return fn()
    except Exception as exc:
        return {"ok": False, "error": f"исключение при выполнении {name}: {exc}"}
    return {"ok": False, "error": "неизвестный вызов"}


# ------------------------------- profile helpers -------------------------------

def refresh_profile_with_display(profile: dict) -> dict:
    missing = profile.get("missing_firmware")
    if missing is None:
        cached = read_json(FIRMWARE_FILE, None)
        missing = cached.get("entries", []) if isinstance(cached, dict) else []
    try:
        updated = profiler.collect_profile(missing_firmware=missing,
                                           firmware_source=profile.get("firmware_check_source") or "profile")
        # сохраняем обновлённый профиль (разрешение экрана появляется только в сессии)
        try:
            profiler.write_profile(updated, HW_PROFILE)
        except OSError as exc:
            log(f"WARN: не удалось обновить /run/hw_profile.json: {exc}")
        return updated
    except Exception as exc:
        log(f"WARN: не удалось обновить профиль с DISPLAY: {exc}")
        return profile


# ----------------------------- deterministic rules -----------------------------

def _dpi_for_resolution(resolution: str | None) -> tuple[int, str]:
    if not resolution:
        return 96, "Разрешение экрана неизвестно — базовый DPI 96"
    m = re.match(r"(\d+)x(\d+)", resolution)
    if not m:
        return 96, f"Не удалось разобрать разрешение '{resolution}' — базовый DPI 96"
    w, h = int(m.group(1)), int(m.group(2))
    if w >= 2560:
        dpi = 144
    elif w >= 1920:
        dpi = 120
    else:
        dpi = 96
    if w < 1920 and h >= 1440:
        dpi = 120
    return dpi, f"Разрешение {resolution} — выбран DPI {dpi}"


def deterministic_plan(profile: dict) -> list[tuple[str, str, dict]]:
    ram = int(profile.get("ram_mb") or 0)
    gpu_virtual = bool(profile.get("gpu_virtual"))
    gpus = profile.get("gpu") or []
    has_battery = bool(profile.get("has_battery"))
    resolution = profile.get("screen_resolution")
    plan: list[tuple[str, str, dict]] = []

    # 1) Композитор XFCE
    if ram < 4096:
        enabled = False
        reason = f"ОЗУ {ram} МБ < 4096 МБ: композитор XFCE отключается для экономии памяти и ускорения отрисовки"
    elif gpu_virtual:
        enabled = False
        reason = "Обнаружен виртуальный/программный GPU — композитор XFCE отключается"
    else:
        enabled = True
        reason = "Достаточно ресурсов (ОЗУ и GPU) — композитор XFCE включается"
    plan.append((reason, "set_xfce_compositor", {"enabled": enabled}))

    # 2) DPI
    dpi, reason = _dpi_for_resolution(resolution)
    plan.append((reason, "set_display_dpi", {"dpi": dpi}))

    # 3) Профиль питания
    if has_battery:
        plan.append(("Обнаружена батарея (ноутбук) — профиль энергосбережения power-saver",
                     "set_power_profile", {"mode": "power-saver"}))
    elif ram < 8192:
        plan.append((f"Питание от сети, ОЗУ {ram} МБ < 8192 МБ — сбалансированный профиль balanced",
                     "set_power_profile", {"mode": "balanced"}))
    else:
        plan.append((f"Питание от сети, ОЗУ {ram} МБ >= 8192 МБ — профиль производительности performance",
                     "set_power_profile", {"mode": "performance"}))

    # 4) Прошивки
    plan.append(("Проверка dmesg на отсутствующие прошивки устройств",
                 "check_missing_firmware", {}))
    return plan


def run_rules(profile: dict, source: str, prefix_reason: str = "") -> tuple[list[dict], dict]:
    steps: list[dict] = []
    for idx, (reason, tool, args) in enumerate(deterministic_plan(profile), start=1):
        result = execute_tool(tool, args)
        steps.append({
            "step": idx,
            "reason": (prefix_reason + "; " + reason) if prefix_reason else reason,
            "tool": tool,
            "arguments": args,
            "result": result,
            "source": source,
        })
        log(f"[{source}] шаг {idx}: {reason} -> {tool}({json.dumps(args, ensure_ascii=False)}) -> ok={result.get('ok')}")
    return steps, {"used": False, "source": source}


# ---------------------------------- LLM mode ----------------------------------

def wait_llm_ready() -> tuple[bool, dict | None, str]:
    """Ждёт готовности llama-server (гонка: XFCE может стартовать раньше загрузки модели)."""
    deadline = time.monotonic() + LLM_READY_TIMEOUT_S
    last_mode = None
    while time.monotonic() < deadline:
        mode = read_json(AI_MODE, None) or {}
        last_mode = mode
        if mode.get("mode") != "llm_local":
            return False, mode, f"режим изменён оркестратором на {mode.get('mode')}: {mode.get('reason')}"
        try:
            with urllib.request.urlopen(LOCAL_HEALTH_URL, timeout=2) as resp:
                if resp.status == 200:
                    # убедимся, что оркестратор уже отметил сервер как running
                    if (mode.get("llama_server") or {}).get("status") == "running":
                        return True, mode, ""
                    # health уже 200, но статус ещё starting — считаем готовым
                    return True, mode, ""
        except Exception:
            pass
        time.sleep(1.0)
    return False, last_mode, f"llama-server не ответил за {int(LLM_READY_TIMEOUT_S)} с"


def compact_profile_for_llm(profile: dict) -> dict:
    return {
        "ram_mb": profile.get("ram_mb"),
        "cpu": {
            "model": (profile.get("cpu") or {}).get("model"),
            "cores": (profile.get("cpu") or {}).get("logical_cores"),
        },
        "gpu": profile.get("gpu"),
        "gpu_virtual": profile.get("gpu_virtual"),
        "device_type": profile.get("device_type"),
        "has_battery": profile.get("has_battery"),
        "resolution": profile.get("screen_resolution"),
        "internet": profile.get("internet"),
        "missing_firmware_count": profile.get("missing_firmware_count"),
    }


def run_llm(profile: dict, mode: dict) -> tuple[list[dict], dict]:
    model = mode.get("model") or "local"
    meta = {
        "used": False,
        "source": "llm",
        "endpoint": LOCAL_BASE_URL,
        "model": model,
        "assistant_text": None,
        "error": None,
    }
    try:
        from openai import OpenAI
    except Exception as exc:
        meta["error"] = f"openai SDK недоступен: {exc}"
        return [], meta
    prompt = (
        "Профиль ПК (JSON):\n" + json.dumps(compact_profile_for_llm(profile), ensure_ascii=False) +
        "\nВызови все необходимые инструменты согласно правилам."
    )
    try:
        client = OpenAI(base_url=LOCAL_BASE_URL, api_key="sk-local-llama",
                        timeout=LLM_REQUEST_TIMEOUT_S, max_retries=0)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            tools=TOOLS_SCHEMA,
            tool_choice="auto",
            temperature=0.0,
            max_tokens=512,
        )
    except Exception as exc:
        meta["error"] = f"ошибка запроса к локальной LLM: {type(exc).__name__}: {exc}"
        log(meta["error"])
        return [], meta

    try:
        msg = resp.choices[0].message
    except Exception as exc:
        meta["error"] = f"неожиданный ответ LLM: {exc}"
        return [], meta
    content = (getattr(msg, "content", None) or "").strip()
    meta["assistant_text"] = content
    tool_calls = list(getattr(msg, "tool_calls", None) or [])
    log(f"LLM ответила: tool_calls={len(tool_calls)}, content={content[:200]!r}")
    if not tool_calls:
        meta["error"] = "LLM не вернула tool_calls"
        return [], meta

    steps: list[dict] = []
    for idx, tc in enumerate(tool_calls, start=1):
        fn = getattr(tc, "function", None)
        name = getattr(fn, "name", "") if fn else ""
        raw_args = getattr(fn, "arguments", "") if fn else ""
        try:
            args = json.loads(raw_args) if raw_args else {}
        except Exception:
            args = {"_raw": raw_args}
        reason = content or f"LLM выбрала инструмент {name} на основе профиля ПК"
        result = execute_tool(name, args)
        steps.append({
            "step": idx,
            "reason": reason,
            "tool": name,
            "arguments": args,
            "result": result,
            "source": "llm",
            "tool_call_id": getattr(tc, "id", None),
        })
        log(f"[llm] шаг {idx}: {reason[:120]!r} -> {name}({json.dumps(args, ensure_ascii=False)}) -> ok={result.get('ok')}")
    meta["used"] = True
    return steps, meta


# ------------------------------------ main ------------------------------------

def main() -> int:
    log("=== Агент №2 (Системный адаптер) запуск ===")
    # 0) ждём файлы оркестратора (он мог ещё не успеть при очень быстром входе)
    for _ in range(30):
        if HW_PROFILE.exists() and AI_MODE.exists():
            break
        time.sleep(1.0)

    profile = read_json(HW_PROFILE, None) or {}
    mode = read_json(AI_MODE, None) or {}
    if not profile:
        log("WARN: /run/hw_profile.json отсутствует или пуст")
    profile = refresh_profile_with_display(profile)
    log(f"Профиль: RAM={profile.get('ram_mb')} МБ, CPU={((profile.get('cpu') or {}).get('model'))}, "
        f"GPU={profile.get('gpu')}, battery={profile.get('has_battery')}, "
        f"screen={profile.get('screen_resolution')}, internet={profile.get('internet')}")
    log(f"Режим оркестратора: {mode.get('mode')} / server={((mode.get('llama_server') or {}).get('status'))} / "
        f"model={mode.get('model')}")

    steps: list[dict] = []
    llm_meta: dict = {"used": False, "source": "rules", "model": mode.get("model"),
                      "endpoint": LOCAL_BASE_URL, "assistant_text": None, "error": None}
    decision_path = "rules"

    if mode.get("mode") == "llm_local":
        ok, mode_now, why = wait_llm_ready()
        if mode_now:
            mode = mode_now
        if ok:
            steps, llm_meta = run_llm(profile, mode)
            if llm_meta.get("used") and steps:
                decision_path = "llm_function_calling"
            else:
                reason_prefix = f"Локальная LLM недоступна/не вернула tool_calls ({llm_meta.get('error')}) — применены детерминированные правила"
                log(reason_prefix)
                steps, _ = run_rules(profile, source="rules_fallback_after_llm_error", prefix_reason=reason_prefix)
                decision_path = "rules_after_llm_error"
        else:
            reason_prefix = f"LLM не готова ({why}) — применены детерминированные правила"
            log(reason_prefix)
            steps, _ = run_rules(profile, source="rules_fallback_after_llm_unavailable", prefix_reason=reason_prefix)
            decision_path = "rules_after_llm_unavailable"
    else:
        log(f"Режим {mode.get('mode')} — детерминированные правила (fallback_rules)")
        steps, _ = run_rules(profile, source="rules")

    summary = (
        f"Агент №2 применил {len(steps)} действий "
        f"({'через локальную LLM Function Calling' if decision_path == 'llm_function_calling' else 'по детерминированным правилам'})."
    )
    report = {
        "generated_at": now_iso(),
        "agent": {
            "id": 2,
            "name": "Системный адаптер",
            "path": "llm_function_calling" if decision_path == "llm_function_calling" else "deterministic_rules",
            "decision_path": decision_path,
            "llm": llm_meta,
        },
        "profile": profile,
        "mode": mode,
        "decisions": steps,
        "summary": summary,
    }
    if write_report(report):
        log(f"Отчёт сохранён: {REPORT} ({decision_path}, шагов: {len(steps)})")
    else:
        log("ERROR: не удалось сохранить /run/sysadmin_report.json")
    log("=== Агент №2 завершил работу ===")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # чтобы ошибка не потерялась в autostart
        log(f"FATAL: {type(exc).__name__}: {exc}")
        try:
            write_report({
                "generated_at": now_iso(),
                "agent": {"id": 2, "name": "Системный адаптер", "decision_path": "fatal_error",
                          "llm": {"used": False, "error": str(exc)}},
                "profile": read_json(HW_PROFILE, {}) or {},
                "mode": read_json(AI_MODE, {}) or {},
                "decisions": [],
                "summary": f"Агент №2 завершился с ошибкой: {exc}",
            })
        except Exception:
            pass
        sys.exit(1)
