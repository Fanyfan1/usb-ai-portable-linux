#!/usr/bin/env python3
"""Профайлер железа для мультиагентного модуля /opt/usb-ai.

Собирает профиль текущего ПК и сохраняет его в /run/hw_profile.json.
Запускается оркестратором от root при старте системы; может быть
перезапущен агентом №2 из пользовательской сессии (тогда DISPLAY доступен
и добавляется разрешение экрана).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_OUTPUT = "/run/hw_profile.json"
RUN_DIR = Path("/run/usb-ai")
FIRMWARE_FILE = RUN_DIR / "firmware_issues.json"

FIRMWARE_PATTERNS = [
    re.compile(r"failed to load firmware", re.I),
    re.compile(r"Direct firmware load for .* failed", re.I),
    re.compile(r"firmware: failed to load", re.I),
    re.compile(r"firmware.*not found", re.I),
    re.compile(r"loading firmware.*failed", re.I),
    re.compile(r"firmware_class:.*(error|fail)", re.I),
]

VIRTUAL_GPU_PATTERN = re.compile(
    r"1234:1111|bochs|qxl|virtio|vmware|virtualbox|cirrus|stdvga|llvmpipe|swrast|simple-framebuffer",
    re.I,
)


def _run(cmd: list[str], timeout: float = 5.0) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as exc:  # pragma: no cover
        return -1, str(exc)


def _which(name: str) -> str:
    return shutil.which(name) or ""


def parse_firmware_errors(text: str) -> list[str]:
    issues: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if any(p.search(line) for p in FIRMWARE_PATTERNS):
            if line not in seen:
                seen.add(line)
                issues.append(line)
        if len(issues) >= 50:
            break
    return issues


def collect_missing_firmware() -> tuple[list[str], str]:
    """Читает dmesg (нужны права root/CAP_SYSLOG) или journalctl -k."""
    source = "dmesg"
    rc, out = _run(["dmesg"], timeout=5)
    if rc != 0:
        source = "journalctl -k -b"
        rc, out = _run(["journalctl", "-k", "-b", "--no-pager", "-q"], timeout=8)
    if rc != 0:
        return [], f"unavailable: {out.strip()[:200]}"
    return parse_firmware_errors(out), source


def save_firmware_issues(issues: list[str], source: str) -> None:
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "collected_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "source": source,
            "count": len(issues),
            "entries": issues,
        }
        tmp = RUN_DIR / "firmware_issues.json.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, FIRMWARE_FILE)
    except Exception:
        pass


def get_ram() -> tuple[int, int]:
    info: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if ":" in line:
                    key, val = line.split(":", 1)
                    parts = val.strip().split()
                    if parts and parts[0].isdigit():
                        info[key] = int(parts[0])
    except OSError:
        pass
    total_mb = round(info.get("MemTotal", 0) / 1024)
    avail_mb = round(info.get("MemAvailable", info.get("MemFree", 0)) / 1024)
    return total_mb, avail_mb


def get_cpu() -> dict:
    model = None
    flags: list[str] = []
    phys_cores: set[tuple[str, str]] = set()
    cur_phys = "0"
    cur_core = None
    threads = 0
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r"^model name\s*:\s*(.+)$", text, re.M)
        if m:
            model = m.group(1).strip()
        m = re.search(r"^flags\s*:\s*(.+)$", text, re.M)
        if m:
            flags = m.group(1).split()
        for block in text.split("\n\n"):
            if "processor" not in block:
                continue
            threads += 1
            pm = re.search(r"^physical id\s*:\s*(\S+)", block, re.M)
            cm = re.search(r"^core id\s*:\s*(\S+)", block, re.M)
            if pm and cm:
                phys_cores.add((pm.group(1), cm.group(1)))
            elif cm:
                phys_cores.add((cur_phys, cm.group(1)))
    except OSError:
        pass
    if not model:
        model = platform.processor() or "unknown"
    physical = len(phys_cores) if phys_cores else threads or os.cpu_count() or 1
    flag_set = set(flags)
    return {
        "model": model,
        "physical_cores": physical,
        "logical_cores": threads or os.cpu_count() or 1,
        "architecture": platform.machine(),
        "has_avx": "avx" in flag_set,
        "has_avx2": "avx2" in flag_set,
        "has_sse4_2": "sse4_2" in flag_set,
    }


def get_gpus() -> tuple[list[str], bool]:
    gpus: list[str] = []
    if _which("lspci"):
        rc, out = _run(["lspci"], timeout=5)
        if rc == 0:
            for line in out.splitlines():
                if re.search(r"vga|3d|display", line, re.I):
                    gpus.append(line.strip())
    elif Path("/sys/bus/pci/devices").is_dir():
        # очень грубый fallback без lspci
        for dev in Path("/sys/bus/pci/devices").iterdir():
            try:
                cls = (dev / "class").read_text().strip()
                if cls.startswith("0x03"):
                    gpus.append(f"{dev.name}: VGA/3D controller (class {cls})")
            except OSError:
                pass
    gpu_virtual = any(VIRTUAL_GPU_PATTERN.search(g) for g in gpus)
    return gpus, gpu_virtual


def get_power() -> dict:
    batteries = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    ac_online = None
    for p in sorted(glob.glob("/sys/class/power_supply/A*")):
        try:
            val = Path(p, "online").read_text().strip()
            if val in ("0", "1"):
                ac_online = val == "1"
                break
        except OSError:
            pass
    return {
        "device_type": "laptop" if batteries else "desktop",
        "has_battery": bool(batteries),
        "batteries": [Path(b).name for b in batteries],
        "ac_online": ac_online,
    }


def get_display() -> dict:
    display = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    info: dict = {
        "DISPLAY": display,
        "resolution": None,
        "width": None,
        "height": None,
        "method": None,
    }
    if not display:
        return info
    if _which("xrandr"):
        rc, out = _run(["xrandr", "--current"], timeout=5)
        if rc == 0:
            for line in out.splitlines():
                if " connected" in line:
                    m = re.search(r"\b(\d{3,5})x(\d{3,5})[+\-]", line)
                    if m:
                        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
                        info["resolution"] = f"{info['width']}x{info['height']}"
                        info["method"] = "xrandr"
                        break
    if not info["resolution"] and _which("xdpyinfo"):
        rc, out = _run(["xdpyinfo"], timeout=5)
        if rc == 0:
            m = re.search(r"dimensions:\s*(\d+)x(\d+)\s+pixels", out)
            if m:
                info["width"], info["height"] = int(m.group(1)), int(m.group(2))
                info["resolution"] = f"{info['width']}x{info['height']}"
                info["method"] = "xdpyinfo"
    return info


def check_internet(timeout: float = 1.2) -> bool:
    for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def _read_os_release() -> str:
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return platform.platform()


def collect_profile(missing_firmware: list[str] | None = None,
                    firmware_source: str | None = None) -> dict:
    """Собирает профиль. Если missing_firmware не передан — читает dmesg сам."""
    if missing_firmware is None:
        missing_firmware, firmware_source = collect_missing_firmware()
    ram_mb, ram_avail_mb = get_ram()
    cpu = get_cpu()
    gpus, gpu_virtual = get_gpus()
    power = get_power()
    display = get_display()
    profile = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "hostname": socket.gethostname(),
        "os": {
            "name": _read_os_release(),
            "kernel": platform.release(),
            "arch": platform.machine(),
        },
        "ram_mb": ram_mb,
        "ram_available_mb": ram_avail_mb,
        "cpu": cpu,
        "gpu": gpus,
        "gpu_virtual": gpu_virtual,
        "device_type": power["device_type"],
        "has_battery": power["has_battery"],
        "batteries": power["batteries"],
        "ac_online": power["ac_online"],
        "display": display,
        "screen_resolution": display.get("resolution"),
        "internet": check_internet(),
        "missing_firmware": missing_firmware,
        "missing_firmware_count": len(missing_firmware),
        "firmware_check_source": firmware_source,
    }
    return profile


def write_profile(profile: dict, output: str | Path = DEFAULT_OUTPUT) -> None:
    path = Path(output)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(profile, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="Собрать профиль железа в JSON")
    ap.add_argument("--output", "-o", default=DEFAULT_OUTPUT)
    ap.add_argument("--no-firmware", action="store_true",
                    help="не читать dmesg (для запуска от непривилегированного пользователя)")
    args = ap.parse_args()

    existing_firmware = None
    existing_source = None
    if args.no_firmware:
        existing_firmware = []
        if FIRMWARE_FILE.exists():
            try:
                data = json.loads(FIRMWARE_FILE.read_text(encoding="utf-8"))
                existing_firmware = data.get("entries", [])
                existing_source = data.get("source")
            except Exception:
                pass
    profile = collect_profile(existing_firmware, existing_source)
    if not args.no_firmware:
        save_firmware_issues(profile["missing_firmware"], profile.get("firmware_check_source") or "dmesg")
    write_profile(profile, args.output)
    print(json.dumps({
        "output": args.output,
        "ram_mb": profile["ram_mb"],
        "cpu": profile["cpu"]["model"],
        "cores": profile["cpu"]["logical_cores"],
        "device_type": profile["device_type"],
        "gpu_virtual": profile["gpu_virtual"],
        "resolution": profile["screen_resolution"],
        "internet": profile["internet"],
        "missing_firmware_count": profile["missing_firmware_count"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
