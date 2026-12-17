# USB AI — переносимый Linux на флешке с мультиагентным ИИ-модулем

Проект для конкурса ИИ-проектов: **загрузочная флешка с полноценным Debian 13 (XFCE)**, которая работает на старых BIOS и современных UEFI (включая Secure Boot), сохраняет все данные и автоматически адаптирует систему под железо конкретного ПК с помощью **мультиагентной ИИ-системы** `/opt/usb-ai/` (Python 3 + llama.cpp, без Docker).

- **Видеодемонстрация:** `Ссылка на видео будет вставлена завтра` — сценарий записи и команды: [`DEMO.md`](DEMO.md)
- **Технический отчёт (полный журнал работ, архитектура, тесты):** [`REPORT.md`](REPORT.md)
- **Репозиторий:** `https://github.com/Fanyfan1/usb-ai-portable-linux`

---

## Что умеет

### Переносимая система
- **Debian 13 (trixie) amd64 + XFCE**, LightDM, вход по логину/паролю (keyring разблокируется корректно).
- **Гибридная загрузка:** MBR + GRUB (legacy BIOS) и FAT32 ESP (0xEF) + подписанный `shim-signed` + `grub-efi-amd64-signed` в `\EFI\BOOT\BOOTX64.EFI` (`--removable`, без записи в NVRAM) — UEFI и Secure Boot.
- **Полное сохранение данных** на ext4; при первом старте на флешке больше образа `cloud-initramfs-growroot` растягивает корневой раздел на весь объём.
- **Офис и браузер:** LibreOffice (Writer/Calc/Impress, русская локализация, справка, орфография), Firefox ESR (рус.).
- **Русская локаль и раскладка:** `ru_RU.UTF-8`, клавиатура `us,ru`, переключение **Alt+Shift**.
- **Wi-Fi:** NetworkManager + nm-applet, прошивки Intel/Realtek/Atheros/Broadcom/AMD/Intel GPU, `gnome-keyring` для сохранения паролей.
- **VPN:** OpenVPN, OpenConnect, L2TP, strongSwan/IPsec, FortiSSL, SSH-туннель, WireGuard + плагины NetworkManager.
- **Оптимизация под флешку:** `noatime,commit=60`, `/tmp` в tmpfs, `zram` вместо swap, journald `volatile` (логи в RAM), без swap-файла.
- **Чистота после QEMU:** fstab только с `UUID=`, сеть только через NetworkManager (без зависаний на несуществующем интерфейсе).

### Мультиагентный модуль `/opt/usb-ai/`
| Компонент | Роль |
|---|---|
| `profiler.py` | Профиль ПК → `/run/hw_profile.json`: ОЗУ (МБ), CPU (модель, ядра/потоки), GPU (`lspci`), батарея/тип устройства, разрешение экрана (при `DISPLAY`), интернет, ошибки прошивок из `dmesg` |
| `orchestrator.py` + `usb-ai-orchestrator.service` | Старт при boot: профилирование, выбор режима по ОЗУ, проверка AVX2/FMA/F16C, запуск и супервизия `llama-server`, `/run/ai_mode.json`; при сбое LLM — корректный переход в `fallback_rules` без бесконечного рестарта |
| `bin/llama-server` + `models/qwen2.5-1.5b-instruct-q4_k_m.gguf` | Локальный OpenAI-совместимый API на `http://127.0.0.1:8080/v1` (`--jinja`, Function Calling), модель Qwen2.5-1.5B-Instruct Q4_K_M (~1.04 ГиБ) |
| `agent_sysadmin.py` + `~/.config/autostart/usb-ai-sysadmin.desktop` | **Агент №2 «Системный адаптер»**: после входа в XFCE читает профиль и режим; в LLM-режиме вызывает инструменты через Function Calling, в `fallback_rules` — по детерминированным правилам; пишет `/run/sysadmin_report.json` |
| `agent_assistant.py` + `usb-ai-assistant.service` + `static/index.html` | **Агент №1 «Помощник пользователя»**: FastAPI + чистый HTML/JS на `http://127.0.0.1:8501`; вкладка чата (контекст из отчёта Агента №2, безопасные инструменты поиска/чтения файлов в `/home/user`, подсказки по системе/Wi-Fi/VPN; в fallback — честное сообщение и поле облачного API-ключа) и вкладка **Explainability** (профиль, режим, цепочка «причина → инструмент → результат») |
| `bin/usb-ai-root-helper` + `/etc/sudoers.d/usb-ai` | Узкий root-хелпер: `power-profile`, `firmware-check`, `restart-orchestrator` — никакого произвольного sudo/shell |
| `download_7b.sh` | Скрипт загрузки Qwen2.5-7B-Instruct Q4_K_M (~4.5 ГБ) на реальной флешке после growroot (проверка свободного места, рестарт оркестратора) |

**Режимы по ОЗУ:**
- `< 4096 МБ` → `fallback_rules`: `llama-server` не запускается, Агент №2 работает по правилам;
- `4096–8191 МБ` → `llm_local`: компактная модель (1.5B/3B), контекст 4096;
- `>= 8192 МБ` → `llm_local`: 7B (если есть в `models/`), иначе компактная.

**Белый список инструментов Агента №2** (жёсткая валидация аргументов):
- `set_xfce_compositor(enabled: bool)` — `xfconf-query -c xfwm4 -p /general/use_compositing`;
- `set_display_dpi(dpi: int)` — `xfconf-query -c xsettings -p /Xft/DPI` (хранится обычное целое DPI: 96/120/144 — `xfsettingsd` сам умножает на 1024 при передаче в Xft);
- `set_power_profile(mode: power-saver|balanced|performance)` — через root-хелпер (PPD → cpufreq governor → маркер предпочтения);
- `check_missing_firmware()` — `dmesg` от root через хелпер + кэш профайлера (работает при `dmesg_restrict=1`).

**Безопасность Агента №1:** `read_text_file`/`search_files` работают только внутри `/home/user`, только текстовые файлы до 300 КБ; облачный API-ключ вводится пользователем в UI, не сохраняется на диске и используется только на время запроса.

---

## Структура репозитория

```
usb-ai/                  исходники модуля /opt/usb-ai/ (Python + llama.cpp обвязка)
  profiler.py
  orchestrator.py
  agent_sysadmin.py
  agent_assistant.py
  static/index.html      веб-интерфейс (чистый HTML/CSS/JS, без CDN)
  bin/usb-ai-root-helper узкий root-хелпер
  systemd/               usb-ai-orchestrator.service, usb-ai-assistant.service
  autostart/             usb-ai-sysadmin.desktop (Агент №2 после входа в XFCE)
  desktop/               ai-assistant.desktop (ярлык «ИИ-Помощник»)
  download_7b.sh
  tmpfiles-usb-ai.conf
  requirements.txt
image-build/             скрипты сборки образа флешки
  preseed.cfg            автоматическая установка Debian 13 (Xfce, MBR: 512M ESP + ext4)
  http_server.py         локальный HTTP-сервер для preseed
  stage1-packages.sh     софт, локали, раскладка, fstab, tmpfs, zram, journald, сеть
  stage2-uefi.sh         BIOS GRUB в MBR + UEFI shim/GRUB removable, проверки
  deploy-ai.sh           развёртывание /opt/usb-ai (venv, права, sudoers, systemd, autostart)
  tools/                 render_serial.py, screendump.py, ppm2png.py (отладка QEMU)
  README.md              пошаговая воспроизводимая сборка
docs/
  screenshots/           скриншоты тестов (чат, Explainability, рабочий стол)
  test-results/          результаты QEMU-тестов (2 ГБ / 6 ГБ, загрузка BIOS/UEFI/Secure Boot)
REPORT.md                полный технический отчёт (архитектура, хронология, тесты, риски)
DEMO.md                  сценарий видеодемонстрации + ссылка на видео
LICENSE                  MIT
```

---

## Быстрый старт (готовая флешка)

1. Запишите raw-образ `usb-linux.img` на флешку **>32 ГБ** побайтово (Rufus в режиме **dd**, balenaEtcher, Win32DiskImager или `dd`). Все данные на флешке будут стёрты.
2. На ПК выберите загрузку с USB (F12/F11/F9/F8/Esc — зависит от прошивки). На UEFI-ПК без записи в NVRAM загрузка идёт через `\EFI\BOOT\BOOTX64.EFI` (подписанный shim Debian). Если прошивка строгая и требует GPT — отключите Secure Boot или включите CSM/Legacy.
3. Вход: пользователь **`user`**, пароль **`portable`** (смените: `passwd`; `sudo` — тот же пароль). На флешке >32 ГБ корень автоматически расширится при первой загрузке.
4. После входа на рабочем столе появится ярлык **«ИИ-Помощник»** → `http://127.0.0.1:8501` (или откройте в Firefox вручную).
   - Агент №2 запускается автоматически после входа в XFCE (autostart) и формирует `/run/sysadmin_report.json`.
   - Сервисы: `systemctl status usb-ai-orchestrator usb-ai-assistant`.
   - Файлы состояния: `/run/hw_profile.json`, `/run/ai_mode.json`, `/run/sysadmin_report.json`, логи в `/run/usb-ai/`.
5. Для тяжёлой модели 7B (на ПК с ≥8 ГБ ОЗУ, после растягивания раздела): `/opt/usb-ai/download_7b.sh`.

---

## Сборка образа с нуля

Требуется: Windows/Linux с QEMU (протестировано на QEMU 11.1, Windows), Python 3, интернет, ~15 ГБ на диске. Пошагово — в [`image-build/README.md`](image-build/README.md). Кратко:

1. Скачать `debian-13.8.0-amd64-netinst.iso` (проверить SHA-256), `qwen2.5-1.5b-instruct-q4_k_m.gguf` (HuggingFace `Qwen/Qwen2.5-1.5B-Instruct-GGUF`), `llama-b13385-bin-ubuntu-x64.tar.gz` (GitHub `ggml-org/llama.cpp`, релиз `b13385`).
2. Создать `portable.qcow2` 9.5 ГиБ (в итоге диск расширяется до **12 ГиБ**: `qemu-img resize build\portable.qcow2 12G` + `resize2fs` + `usb-growfs.service`), поднять `http_server.py` с `preseed.cfg`, запустить QEMU с `-kernel/-initrd` из ISO и параметрами `auto=true priority=critical url=http://10.0.2.2:8000/preseed.cfg`.
3. Дождаться poweroff, загрузить образ, подключиться по SSH (ключ сборки) и выполнить `stage1-packages.sh` → `stage2-uefi.sh` → `deploy-ai.sh` (установить `image-build/usb-growfs.service` в `/etc/systemd/system/` и включить).
4. Провести QEMU-тесты (`-m 2048`, `-m 6144`, `-cpu max`, а также BIOS/UEFI/Secure Boot, сохранение данных, growroot).
5. Убрать отладочный SSH-ключ/автовход, почистить кэши (`image-build/finalize.sh`), конвертировать `qemu-img convert -O raw portable.qcow2 usb-linux.img` и записать на флешку (Rufus dd / raw-запись).

---

## Тестирование

Подробные результаты и логи — в [`REPORT.md`](REPORT.md) и [`docs/test-results/`](docs/test-results/).

| Тест | Ожидаемый/полученный результат |
|---|---|
| QEMU `-m 2048 -cpu max` (2 ГБ ОЗУ) | `fallback_rules`, `llama-server` не запущен, отчёт Агента №2 создан по правилам, композитор XFCE отключён, `http://127.0.0.1:8501` отвечает, чат сообщает об отсутствии локальной LLM и предлагает поле API-ключа |
| QEMU `-m 6144 -cpu max` (6 ГБ ОЗУ) | `llm_local`, `llama-server` поднят с Qwen2.5-1.5B, Агент №2 отработал через LLM Function Calling, Агент №1 отвечает в чате |
| Загрузка legacy BIOS (SeaBIOS) | успешная загрузка через MBR/GRUB |
| Загрузка UEFI (OVMF) | успешная загрузка через `\EFI\BOOT\BOOTX64.EFI` (shim → GRUB) |
| Загрузка UEFI + Secure Boot | успешная загрузка с включённым Secure Boot |
| Сохранение данных | файл в `/home/user` сохраняется после перезагрузки |
| Авторастягивание раздела | после увеличения образа до 24 ГБ корень занимает весь объём |

---

## Ограничения

- Только 64-битные ПК (x86_64); на CPU без AVX2/FMA/F16C ИИ-режим автоматически переключается в `fallback_rules`.
- MBR выбран ради старых BIOS; на отдельных строгих корпоративных UEFI, требующих GPT и Secure Boot, может понадобиться отключить Secure Boot или включить CSM.
- Запуск QEMU без аппаратного ускорения (TCG) медленный; для ИИ-тестов обязателен `-cpu max` (иначе нет AVX2).
- Журнал systemd в `volatile` (в RAM) — логи не переживают перезагрузку (сделано для ресурса флешки).

## Лицензия

MIT — см. [`LICENSE`](LICENSE).
