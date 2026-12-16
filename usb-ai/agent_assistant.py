#!/usr/bin/env python3
"""Агент №1 — Помощник пользователя (/opt/usb-ai/agent_assistant.py).

Лёгкий веб-интерфейс на FastAPI + чистый HTML/JS (без сборки) на http://127.0.0.1:8501.
Вкладки:
  1) Чат с помощником — знает контекст /run/sysadmin_report.json, имеет безопасные
     инструменты поиска/чтения текстовых файлов в /home/user и подсказки по
     системе/Wi-Fi/VPN. В fallback_rules честно сообщает, что локальная LLM не
     запущена, и принимает облачный API-ключ.
  2) Лог Агента №2 (Explainability) — отдаёт /run/sysadmin_report.json.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

BASE = Path("/opt/usb-ai")
STATIC_INDEX = BASE / "static" / "index.html"
HW_PROFILE = Path("/run/hw_profile.json")
AI_MODE = Path("/run/ai_mode.json")
REPORT = Path("/run/sysadmin_report.json")

HOME_DIR = Path("/home/user").resolve()
LOCAL_BASE_URL = "http://127.0.0.1:8080/v1"
LOCAL_HEALTH_URL = "http://127.0.0.1:8080/health"
LLM_HTTP_TIMEOUT_S = 240.0
MAX_FILE_BYTES = 300_000
MAX_RETURN_CHARS = 8000
SEARCH_LIMIT = 25
TEXT_EXTS = {
    ".txt", ".md", ".conf", ".cfg", ".ini", ".json", ".csv", ".tsv", ".log",
    ".sh", ".py", ".desktop", ".ovpn", ".yaml", ".yml", ".xml", ".html", ".htm",
    ".css", ".js", ".sql", ".service", ".rules",
}

app = FastAPI(title="USB AI Assistant", version="1.0")


class ChatRequest(BaseModel):
    message: str
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def local_llm_available() -> tuple[bool, str]:
    mode = read_json(AI_MODE, None) or {}
    if mode.get("mode") != "llm_local":
        return False, f"режим {mode.get('mode') or 'неизвестен'}"
    status = (mode.get("llama_server") or {}).get("status")
    if status not in ("running", "starting"):
        return False, f"llama-server: {status}"
    try:
        with urllib.request.urlopen(LOCAL_HEALTH_URL, timeout=1.5) as resp:
            if resp.status == 200:
                return True, "ok"
            return False, f"health HTTP {resp.status}"
    except Exception as exc:
        return False, f"health недоступен: {type(exc).__name__}"


# --------------------------- safe assistant tools ---------------------------

def _user_path(raw: str) -> Path:
    p = Path(str(raw)).expanduser()
    if not p.is_absolute():
        p = HOME_DIR / p
    resolved = p.resolve()
    if resolved != HOME_DIR and HOME_DIR not in resolved.parents:
        raise ValueError("доступ разрешён только к файлам внутри /home/user")
    return resolved


def tool_search_files(query: str) -> dict:
    if not isinstance(query, str) or not (1 <= len(query.strip()) <= 120):
        return {"ok": False, "error": "query должен быть строкой длиной 1..120 символов"}
    q = query.strip().lower()
    results: list[dict] = []
    scanned = 0
    if not HOME_DIR.exists():
        return {"ok": False, "error": "/home/user не существует"}
    for root, dirs, files in os.walk(HOME_DIR, followlinks=False):
        # пропускаем скрытые и тяжёлые каталоги
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "snap")]
        for name in files:
            full = Path(root) / name
            try:
                if full.is_symlink():
                    continue
                rel = str(full.relative_to(HOME_DIR))
                size = full.stat().st_size
            except OSError:
                continue
            if q in name.lower():
                results.append({"path": str(full), "relative": rel, "name": name, "size": size, "match": "name"})
                if len(results) >= SEARCH_LIMIT:
                    return {"ok": True, "query": query, "count": len(results), "results": results, "truncated": True}
                continue
            if (full.suffix.lower() in TEXT_EXTS and size <= 120_000 and scanned < 600):
                scanned += 1
                try:
                    text = full.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                pos = text.lower().find(q)
                if pos >= 0:
                    start = max(0, pos - 60)
                    preview = text[start:pos + len(q) + 100].replace("\n", " ")
                    results.append({"path": str(full), "relative": rel, "name": name, "size": size,
                                    "match": "content", "preview": preview})
                    if len(results) >= SEARCH_LIMIT:
                        return {"ok": True, "query": query, "count": len(results), "results": results, "truncated": True}
    return {"ok": True, "query": query, "count": len(results), "results": results, "truncated": False}


def tool_read_text_file(path: str) -> dict:
    try:
        target = _user_path(path)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    if not target.exists():
        return {"ok": False, "error": f"файл не найден: {path}"}
    if target.is_dir():
        return {"ok": False, "error": "это каталог, а не файл"}
    try:
        size = target.stat().st_size
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    if size > MAX_FILE_BYTES:
        return {"ok": False, "error": f"файл слишком большой ({size} байт > {MAX_FILE_BYTES}); чтение ограничено"}
    try:
        raw = target.read_bytes()
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    if b"\x00" in raw[:2048]:
        return {"ok": False, "error": "файл выглядит бинарным — чтение текстовых файлов ограничено"}
    text = raw.decode("utf-8", errors="replace")
    truncated = len(text) > MAX_RETURN_CHARS
    return {
        "ok": True,
        "path": str(target),
        "size": size,
        "truncated": truncated,
        "content": text[:MAX_RETURN_CHARS],
    }


SYSTEM_HINTS = {
    "system": (
        "Система: переносимый Debian 13 (trixie) с XFCE на загрузочной флешке.\n"
        "- Сведения о ПК и действиях Агента №2: вкладка «Лог Агента №2» или /run/sysadmin_report.json.\n"
        "- Свободное место: `df -h`; память/CPU: `free -h`, `lscpu`; USB-накопители: `lsblk -o NAME,SIZE,MODEL,TRAN`.\n"
        "- Пользователь: user, пароль по умолчанию: portable (смените командой `passwd`).\n"
        "- Установка программ: `sudo apt update && sudo apt install <пакет>` (нужен интернет).\n"
        "- На флешке >32 ГБ корневой раздел автоматически расширяется при первой загрузке (growroot).\n"
        "- Журнал systemd хранится в RAM (Storage=volatile), чтобы не изнашивать флешку."
    ),
    "wifi": (
        "Wi-Fi:\n"
        "1) Кликните значок сети в панели XFCE (nm-applet) → выберите сеть → введите пароль.\n"
        "2) Через терминал: `nmcli device wifi list`, затем `nmcli device wifi connect \"ИМЯ_СЕТИ\" password \"ПАРОЛЬ\"`.\n"
        "3) Если Wi-Fi не виден: `rfkill list` и `sudo rfkill unblock wifi`; проверьте `lspci -k | grep -A3 -i network`.\n"
        "4) Пароли Wi-Fi сохраняются в связке ключей (gnome-keyring) и подключаются автоматически.\n"
        "5) Для корпоративных сетей WPA2-Enterprise: nm-connection-editor → 802.1X."
    ),
    "vpn": (
        "VPN (NetworkManager + плагины):\n"
        "- Графически: значок сети в панели → «VPN-подключения» → «Добавить VPN» (OpenVPN, OpenConnect, L2TP, strongSwan/IPsec, FortiSSL, SSH-туннель, WireGuard).\n"
        "- OpenVPN из файла .ovpn: `nmcli connection import type openvpn file /home/user/файл.ovpn`, затем подключение через меню или `nmcli connection up <имя>`.\n"
        "- WireGuard: `sudo apt install wireguard-tools`, конфиг в /etc/wireguard/wg0.conf, `sudo wg-quick up wg0`.\n"
        "- CLI OpenVPN: `sudo openvpn --config /home/user/файл.ovpn`.\n"
        "- Проверка: `ip a`, `ip route`, `curl ifconfig.me`."
    ),
}


def tool_get_system_hint(topic: str) -> dict:
    if not isinstance(topic, str) or topic not in SYSTEM_HINTS:
        return {"ok": False, "error": f"topic должен быть одним из {list(SYSTEM_HINTS)}"}
    return {"ok": True, "topic": topic, "hint": SYSTEM_HINTS[topic]}


ASSISTANT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": "Ищет файлы по имени и содержимому (текстовые файлы) в /home/user.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "строка поиска"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_text_file",
            "description": "Читает текстовый файл внутри /home/user (до 300 КБ).",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string", "description": "путь к файлу (абсолютный в /home/user или относительный)"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_hint",
            "description": "Возвращает подсказку по системе, Wi-Fi или VPN.",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string", "enum": ["system", "wifi", "vpn"]}},
                "required": ["topic"],
            },
        },
    },
]


def execute_assistant_tool(name: str, arguments: dict) -> dict:
    try:
        if name == "search_files":
            return tool_search_files(arguments.get("query"))
        if name == "read_text_file":
            return tool_read_text_file(arguments.get("path"))
        if name == "get_system_hint":
            return tool_get_system_hint(arguments.get("topic"))
    except Exception as exc:
        return {"ok": False, "error": f"ошибка инструмента {name}: {exc}"}
    return {"ok": False, "error": f"инструмент '{name}' не входит в белый список"}


def build_context() -> str:
    report = read_json(REPORT, None) or {}
    mode = read_json(AI_MODE, None) or {}
    profile = read_json(HW_PROFILE, None) or report.get("profile") or {}
    agent = report.get("agent") or {}
    decisions = report.get("decisions") or []
    ctx = {
        "profile": {
            "ram_mb": profile.get("ram_mb"),
            "cpu": (profile.get("cpu") or {}).get("model"),
            "cores": (profile.get("cpu") or {}).get("logical_cores"),
            "gpu": profile.get("gpu"),
            "gpu_virtual": profile.get("gpu_virtual"),
            "device_type": profile.get("device_type"),
            "screen_resolution": profile.get("screen_resolution"),
            "internet": profile.get("internet"),
            "missing_firmware_count": profile.get("missing_firmware_count"),
        },
        "ai_mode": {
            "mode": mode.get("mode"),
            "model": mode.get("model"),
            "server": (mode.get("llama_server") or {}).get("status"),
            "reason": mode.get("reason"),
        },
        "agent2": {
            "decision_path": agent.get("decision_path"),
            "llm_used": (agent.get("llm") or {}).get("used"),
            "summary": report.get("summary"),
            "actions": [
                {"tool": d.get("tool"), "arguments": d.get("arguments"),
                 "ok": (d.get("result") or {}).get("ok"), "source": d.get("source")}
                for d in decisions
            ][:12],
        },
    }
    return json.dumps(ctx, ensure_ascii=False)


def assistant_system_prompt() -> str:
    return (
        "Ты — «ИИ-Помощник» в переносной Linux-системе (Debian 13 XFCE на флешке). "
        "Отвечай по-русски, дружелюбно и кратко. Используй контекст отчёта Агента №2. "
        "Для поиска/чтения файлов в /home/user и подсказок по системе, Wi-Fi и VPN используй доступные инструменты. "
        "Не выдумывай содержимое файлов — если нужно, вызови инструмент. "
        "Контекст системы (JSON): " + build_context()
    )


def run_llm_chat(client, model: str, user_message: str, max_rounds: int = 3) -> tuple[str, list[dict]]:
    messages: list[dict] = [
        {"role": "system", "content": assistant_system_prompt()},
        {"role": "user", "content": user_message},
    ]
    trace: list[dict] = []
    for _round in range(max_rounds):
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=ASSISTANT_TOOLS,
            tool_choice="auto",
            temperature=0.2,
            max_tokens=384,
        )
        msg = resp.choices[0].message
        tool_calls = list(getattr(msg, "tool_calls", None) or [])
        content = (getattr(msg, "content", None) or "").strip()
        if not tool_calls:
            return content or "Готово.", trace
        messages.append({
            "role": "assistant",
            "content": content,
            "tool_calls": [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in tool_calls
            ],
        })
        for tc in tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments) if tc.function.arguments else {}
            except Exception:
                args = {"_raw": tc.function.arguments}
            result = execute_assistant_tool(name, args)
            trace.append({"tool": name, "arguments": args, "result": result})
            payload = json.dumps(result, ensure_ascii=False)
            if len(payload) > 6000:
                payload = payload[:6000] + "...(обрезано)"
            messages.append({"role": "tool", "tool_call_id": tc.id, "name": name, "content": payload})
    # последний ответ без инструментов
    resp = client.chat.completions.create(
        model=model, messages=messages, temperature=0.2, max_tokens=384,
    )
    return (resp.choices[0].message.content or "").strip() or "Готово.", trace


# ---------------------------------- routes ----------------------------------

@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    try:
        html = STATIC_INDEX.read_text(encoding="utf-8")
    except OSError as exc:
        html = f"<h1>USB AI Assistant</h1><p>Не найден {STATIC_INDEX}: {exc}</p>"
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/api/status")
def api_status() -> dict:
    mode = read_json(AI_MODE, None) or {}
    report = read_json(REPORT, None) or {}
    available, detail = local_llm_available()
    profile = read_json(HW_PROFILE, None) or {}
    return {
        "llm_available": available,
        "llm_detail": detail,
        "mode": mode.get("mode"),
        "mode_label": mode.get("mode_label"),
        "ram_mb": mode.get("ram_mb") or profile.get("ram_mb"),
        "model": mode.get("model"),
        "model_class": mode.get("model_class"),
        "context_size": mode.get("context_size"),
        "server": mode.get("llama_server"),
        "report_ready": bool(report.get("decisions") or report.get("generated_at")),
        "report_generated_at": report.get("generated_at"),
        "profile": {
            "ram_mb": profile.get("ram_mb"),
            "cpu": profile.get("cpu"),
            "gpu": profile.get("gpu"),
            "gpu_virtual": profile.get("gpu_virtual"),
            "device_type": profile.get("device_type"),
            "screen_resolution": profile.get("screen_resolution"),
            "internet": profile.get("internet"),
        },
    }


@app.get("/api/report")
def api_report() -> JSONResponse:
    report = read_json(REPORT, None)
    if not report:
        return JSONResponse({"ready": False, "message": "Отчёт Агента №2 ещё не готов"}, status_code=200)
    return JSONResponse({"ready": True, **report})


@app.post("/api/chat")
def api_chat(req: ChatRequest) -> JSONResponse:
    message = (req.message or "").strip()
    if not message:
        return JSONResponse({"reply": "Введите вопрос.", "tool_trace": [], "llm_available": local_llm_available()[0]}, status_code=200)
    if len(message) > 4000:
        return JSONResponse({"reply": "Сообщение слишком длинное (максимум 4000 символов).", "tool_trace": [], "llm_available": local_llm_available()[0]}, status_code=200)

    available, detail = local_llm_available()
    mode = read_json(AI_MODE, None) or {}
    api_key = (req.api_key or "").strip()
    tool_trace: list[dict] = []

    if available:
        try:
            from openai import OpenAI
            client = OpenAI(base_url=LOCAL_BASE_URL, api_key="sk-local-llama",
                            timeout=LLM_HTTP_TIMEOUT_S, max_retries=0)
            model = mode.get("model") or "local"
            reply, tool_trace = run_llm_chat(client, model, message)
            return JSONResponse({"reply": reply, "tool_trace": tool_trace, "llm_available": True,
                                 "backend": "local", "model": model})
        except Exception as exc:
            # локальная LLM не ответила — честно сообщаем; если дан облачный ключ, пробуем его
            local_error = f"{type(exc).__name__}: {exc}"
            if not api_key:
                return JSONResponse({
                    "reply": (f"Локальная LLM не ответила ({local_error}). "
                              "Проверьте /run/ai_mode.json и лог /run/usb-ai/llama-server.log, "
                              "или введите облачный API-ключ в поле ниже."),
                    "tool_trace": tool_trace, "llm_available": False, "error": local_error,
                    "need_api_key": True,
                })
    if not api_key:
        ram = mode.get("ram_mb") or (read_json(HW_PROFILE, {}) or {}).get("ram_mb")
        if mode.get("mode") == "fallback_rules":
            why = (f"система работает в режиме fallback_rules (ОЗУ {ram} МБ; "
                   f"llama-server не запущен: {mode.get('reason') or 'экономия памяти'})")
        else:
            why = f"локальная LLM недоступна ({detail})"
        reply = (
            f"Локальная LLM сейчас не запущена: {why}. "
            "Я не могу сгенерировать ответ без модели. "
            "Введите облачный API-ключ (например, OpenAI) в поле ниже — и я отвечу через внешнюю модель; "
            "либо перезагрузитесь на ПК с ОЗУ ≥ 4 ГБ, чтобы заработала локальная модель Qwen2.5."
        )
        return JSONResponse({
            "reply": reply, "tool_trace": [], "llm_available": False,
            "backend": "fallback_rules", "need_api_key": True,
        })

    # облачный API-ключ от пользователя (используется только на время запроса, не сохраняется)
    try:
        from openai import OpenAI
        base_url = (req.base_url or "").strip() or "https://api.openai.com/v1"
        model = (req.model or "").strip() or "gpt-4o-mini"
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=90.0, max_retries=0)
        reply, tool_trace = run_llm_chat(client, model, message)
        return JSONResponse({"reply": reply, "tool_trace": tool_trace, "llm_available": False,
                             "backend": "cloud", "model": model})
    except Exception as exc:
        return JSONResponse({
            "reply": f"Не удалось получить ответ от облачной модели: {type(exc).__name__}: {exc}",
            "tool_trace": tool_trace, "llm_available": False, "backend": "cloud_error",
            "need_api_key": True,
        })
