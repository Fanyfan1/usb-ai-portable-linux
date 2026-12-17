# Переносимый Linux на флешке + мультиагентный ИИ-модуль — отчёт о работе

> Рабочий журнал проекта. Обновляется по мере выполнения этапов.
> Последнее обновление: **2026-12-17 14:46** (локальное время).
> Рабочая папка: `C:\Users\V\Documents\Opencode_Project\linux ustan`
> Целевой носитель: реальная USB-флешка >32 ГБ (запись — после сборки образа). Раздел `L:` не используется и не изменяется.

---

## 1. Цель проекта

1. **Переносимая Linux-система на флешке** (>32 ГБ), с полноценным сохранением данных:
   - загрузка на старых ПК (**legacy BIOS**) и современных (**UEFI**, по возможности с **Secure Boot**);
   - офис (LibreOffice), браузер (Firefox ESR), Wi-Fi (NetworkManager + прошивки), VPN-клиенты, русская локаль и раскладка `us,ru` (Alt+Shift);
   - после клонирования на флешку >32 ГБ корневой раздел автоматически растягивается на весь объём.
2. **Конкурсный мультиагентный модуль** `/opt/usb-ai/` (без Docker, Python 3 + llama.cpp):
   - оркестратор + профайлер железа + локальный `llama-server` (OpenAI-совместимый API, Function Calling);
   - Агент №2 «Системный адаптер» (XFCE autostart, белый список безопасных инструментов, LLM или детерминированные правила);
   - Агент №1 «Помощник пользователя» (FastAPI + HTML/JS на `127.0.0.1:8501`, 2 вкладки: чат и лог Explainability);
   - компактная модель Qwen2.5-1.5B-Instruct Q4_K_M в образе; скрипт `download_7b.sh` для 7B на реальной флешке.

---

## 2. Окружение и ограничения

| Параметр | Значение |
|---|---|
| ОС хоста | Windows, UEFI, GPT |
| Права | **без администратора** (UAC-операции недоступны; запись на физическую USB потребует подтверждения пользователя) |
| CPU / RAM | AMD Ryzen 7 5800H, 8 ядер / 16 потоков, 60 ГБ ОЗУ |
| QEMU | 11.1.0 (`C:\Program Files\qemu`), ускорители: TCG (софт), WHPX — **недоступен** (`No accelerator found`) → все ВМ работают медленно в программной эмуляции |
| Прошивки QEMU | SeaBIOS (legacy BIOS), OVMF `edk2-x86_64-code.fd` / `edk2-x86_64-secure-code.fd` (UEFI / Secure Boot) |
| Python хоста | 3.13.15 |
| WSL | не установлен |
| Модель GPU | в QEMU: стандартный VGA (`1234:1111`, bochs-drm) |
| Диски | Disk 1: C: (1907 ГБ); Disk 0: D: (944 ГБ) + **L: (10.25 ГБ NTFS, метка `linux`, пустой)** |
| L: | **не тронут**: 10.21 ГБ свободно, только системные папки; в начале был тест записи `L:\wtest.bin` (~200 МБ), сразу удалён |
| Свободно на C: | ~572 ГБ (хост; временные файлы сборки) |
| Правки Windows | никаких: реестр, BCD, загрузчик, разделы физических дисков не затрагивались |

**Важно:** вся работа с разметкой/загрузчиками идёт **внутри файла-образа** виртуального диска QEMU. Загрузчик Windows (EFI-раздел диска C:) не затрагивается.

---

## 3. Текущий статус (кратко)

| Этап | Статус |
|---|---|
| Скачивание и проверка ISO Debian 13.8.0 netinst | ✅ выполнено, SHA-256 совпал |
| Автоматическая установка Debian в QEMU (preseed, legacy BIOS) | ✅ образ загрузился (установка была прервана сервером на 89% finish-install, но система работоспособна) |
| XFCE + LightDM (вместо ошибочно установленного GNOME) | ✅ GNOME/gdm3 удалены, XFCE/LightDM настроены, дефолтная сессия `xfce` |
| Образ 12 ГиБ + авторасширение ФС | ✅ `qemu-img resize 12G`, `resize2fs`, `usb-growfs.service` (проверено на копии 24 ГиБ) |
| Скачивание llama.cpp b13385 и Qwen2.5-1.5B-Instruct Q4_K_M | ✅ выполнено |
| Код ИИ-модуля `/opt/usb-ai/` | ✅ развёрнут в образе (`/opt/usb-ai` ~1,2 ГБ), сервисы active |
| Пост-настройка (`stage1`, `stage2`, `deploy-ai`) | ✅ выполнены в образе, скрипты исправлены по итогам прогона |
| Тесты ИИ в QEMU (2 ГБ / 6 ГБ + чат + fallback) | ✅ пройдены (см. раздел 13.2) |
| Тесты загрузки: BIOS, UEFI, Secure Boot, сохранение, growroot | ✅ пройдены (см. раздел 13.2) |
| Финализация образа, raw-образ 12 ГиБ | ✅ выполнены (см. раздел 13.3) |
| Публичный репозиторий и презентация | ✅ обновлены (см. раздел 13.4) |
| Запись raw-образа на флешку Kingston 57,7 ГБ | ✅ выполнена и сверена по SHA-256 (см. раздел 13.4) |

---

## 4. Хронология выполненного

1. **Диагностика:** проверены диски/разделы (`Get-Disk`, `Get-Partition`, `Get-Volume`), содержимое L:, инструменты (QEMU, Python, tar, curl), интернет, виртуализация, права. Подтверждено: L: — пустой NTFS-раздел 10.25 ГБ на Disk 0; администратора нет; WSL нет; WHPX нет.
2. **Согласование схемы:** L: как «эмуляция флешки» → решили собирать образ на C:, затем по просьбе пользователя — **вообще не трогать L:**, а готовый raw-образ завтра записать прямо на реальную флешку (потребуется UAC и подтверждение выбора диска).
3. **Скачан ISO:** `iso\debian-13.8.0-amd64-netinst.iso` (758 МБ), SHA-256:
   `3770c7a54890f7574a68a8b402e553806a81d6bccfb379554caad3a9a857931e` — совпал с `SHA256SUMS`.
4. **Подготовлена автоматическая установка:** preseed + HTTP-сервер на `127.0.0.1:8000` + SSH-ключ сборки (`build\id_ed25519`).
5. **Запущена установка в QEMU** (legacy BIOS, SeaBIOS; QEMU TCG, 8 vCPU, 4 ГБ RAM; монитор на `127.0.0.1:4444`; SSH-проброс `127.0.0.1:2222 → guest:22`). Установка идёт медленно из-за программной эмуляции (однопоточные этапы), но без ошибок:
   - загрузка компонентов установщика → сеть → разметка (MBR: 512 МБ FAT32 `/boot/efi` + ext4 `/`) → базовая система → выбор пакетов (`xfce-desktop` + openssh и др.) → настройка пакетов.
   - По логам сериала отслеживался прогресс (собственный ANSI-рендерер `scripts/render_serial.py`), проверялись скриншоты через HMP `screendump` (`scripts/screendump.py` + `scripts/ppm2png.py`).
6. **Параллельно скачаны ИИ-компоненты на хост:**
   - `build\ai\qwen2.5-1.5b-instruct-q4_k_m.gguf` с HuggingFace `Qwen/Qwen2.5-1.5B-Instruct-GGUF` — 1 117 320 736 байт;
   - `build\ai\llama-b13385-bin-ubuntu-x64.tar.gz` из GitHub `ggml-org/llama.cpp` релиз `b13385` — 24 611 301 байт (внутри `llama-server`, `libllama*.so`, `libggml*.so`, CPU-варианты alderlake/haswell/zen4/x64 и др.).
   - Проверены альтернативные URL для 7B (bartowski `Qwen2.5-7B-Instruct-Q4_K_M.gguf`, ~4466 МБ) — для `download_7b.sh`.
7. **Написан весь код ИИ-модуля и скрипты развёртывания** (см. разделы 6–8), учтены замечания ревью (см. раздел 9).

---

## 5. Архитектура образа флешки

- **Формат:** raw-диск, виртуальный размер **12 ГиБ** (12 884 901 888 байт; расширен с 9.5 ГиБ из-за нехватки места после установки XFCE/LibreOffice/ИИ-модуля), таблица разделов **MBR (msdos)** — для совместимости со старыми BIOS.
- **Раздел 1:** 487 МБ, FAT32, тип **0xEF (EFI System Partition)**, флаг bootable, монтируется в `/boot/efi` (noatime).
- **Раздел 2:** ext4, корень `/`, опции `defaults,noatime,commit=60`.
- **Swap:** отсутствует; вместо него `zram-tools` (lz4, 25% RAM, priority 100), сервис включён.
- **Загрузка:**
  - **Legacy BIOS:** MBR → GRUB (`grub-pc-bin`, target `i386-pc`, core.img в зазоре 1 МиБ после MBR) → `/boot/grub/grub.cfg` → ядро.
  - **UEFI:** прошивка → `\EFI\BOOT\BOOTX64.EFI` (подписанный **shim** Debian, `--removable`/`--force-extra-removable`-путь, без записи в NVRAM) → `grubx64.efi` (подписанный Debian) → GRUB → ядро. Также устанавливается обычный путь `\EFI\debian\`.
  - **Secure Boot:** используются `shim-signed` + `grub-efi-amd64-signed` + подписанное ядро Debian; проверка в OVMF `edk2-x86_64-secure-code.fd`.
  - Проверка: SHA-256 `EFI/BOOT/BOOTX64.EFI` должен совпадать с `shimx64.efi.signed`, а не с `grubx64.efi`.
- **Авторастягивание:** пакет `cloud-initramfs-growroot` расширяет **раздел 2** на весь объём, а добавленный `usb-growfs.service` (`resize2fs /dev/sda2` при загрузке, enabled) растягивает **файловую систему** ext4. Проверено на копии образа 24 ГиБ: корень автоматически стал 24G.
- **Оптимизации под флешку:** `noatime,commit=60` для корня; `/tmp` → tmpfs (`size=1G,mode=1777,noatime`); journald `Storage=volatile`, `RuntimeMaxUse=100M`; zram; без swap-файла.
- **Чистка следов QEMU:** fstab только с `UUID=...`; `/etc/network/interfaces` только `lo` (остальное в бэкап `/root/network-interfaces.d.bak`); `NetworkManager` `managed=true`; `networking.service` отключён; resolv.conf под управлением NM.
- **Пользователь:** `user` / пароль `portable` (группы: sudo, netdev, audio, video, plugdev, lpadmin, scanner, bluetooth и др.); root без пароля входа, SSH-ключ сборки отключается в финале. LightDM — вход по паролю (без автовхода), чтобы `pam_gnome_keyring` корректно разблокировал связку ключей.
- **Локаль/раскладка:** `LANG=ru_RU.UTF-8` (+en), `/etc/default/keyboard`: `us,ru`, переключение `grp:alt_shift_toggle` (Alt+Shift), часовой пояс Europe/Moscow.

---

## 6. Программное обеспечение в образе

Устанавливается в базовой установке (preseed, `task xfce-desktop`) и в `stage1`:
- **Офис:** `libreoffice`, `libreoffice-gtk3`, `libreoffice-l10n-ru`, `libreoffice-help-ru`, `hunspell-ru`, `hyphen-ru`, `mythes-ru`.
- **Браузер:** `firefox-esr`, `firefox-esr-l10n-ru`.
- **Wi-Fi/сеть:** `network-manager-gnome`, `gnome-keyring`, `libpam-gnome-keyring`, `modemmanager`, `mobile-broadband-provider-info`, `usb-modeswitch`; прошивки: `firmware-linux`, `firmware-iwlwifi`, `firmware-realtek`, `firmware-atheros`, `firmware-brcm80211`, `firmware-misc-nonfree`, `firmware-sof-signed`, `firmware-amd-graphics`, `firmware-intel-graphics`, `firmware-intel-misc`, `firmware-mediatek` (если есть в репо), `intel-microcode`, `amd64-microcode` (если есть).
- **VPN:** `openvpn`, `network-manager-openvpn(-gnome)`, `openconnect`, `network-manager-openconnect(-gnome)`, `network-manager-l2tp(-gnome)`, `network-manager-strongswan`, `network-manager-fortisslvpn(-gnome)`, `network-manager-ssh(-gnome)`, `wireguard`, `wireguard-tools`, `libstrongswan-extra-plugins`, `libcharon-extra-plugins`.
- **Утилиты/десктоп:** `gvfs-backends`, `gvfs-fuse`, `thunar-archive-plugin`, `file-roller`, `p7zip-full`, `unzip`, `zip`, `xarchiver`, `xfce4-whiskermenu-plugin`, `xfce4-taskmanager`, `xfce4-clipman-plugin`, `xfce4-notifyd`, `xfce4-pulseaudio-plugin`, `xfce4-screenshooter`, `xfce4-terminal`, `mousepad`, `ristretto`, `gparted`, `dosfstools`, `mtools`, шрифты `fonts-noto-core`, `fonts-noto-color-emoji`, `fonts-liberation`, `fonts-dejavu-core`, `ntfs-3g`, `exfatprogs`, `htop`, `zram-tools`, `mokutil`, `efibootmgr`, `cloud-initramfs-growroot`.
- **Для ИИ-модуля (deploy-ai.sh):** `python3-venv`, `python3-pip`, `pciutils`, `x11-xserver-utils`, `power-profiles-daemon`, `curl`.

---

## 7. Мультиагентный модуль `/opt/usb-ai/`

### 7.1. Состав

| Файл/путь | Назначение |
|---|---|
| `/opt/usb-ai/venv` | виртуальное окружение: `fastapi`, `uvicorn`, `openai`, `psutil`, `requests` |
| `/opt/usb-ai/bin/llama-server` (+ `lib*.so*` рядом) | релизный бинарник llama.cpp **b13385** (Ubuntu x64), OpenAI API на `127.0.0.1:8080/v1`, `--jinja` для Function Calling; запускается с `LD_LIBRARY_PATH=/opt/usb-ai/bin` |
| `/opt/usb-ai/bin/usb-ai-root-helper` | узкий root-хелпер (единственное в sudoers): `power-profile <mode>`, `firmware-check`, `restart-orchestrator` |
| `/opt/usb-ai/models/qwen2.5-1.5b-instruct-q4_k_m.gguf` | компактная офлайн-модель (~1.04 ГиБ) |
| `/opt/usb-ai/download_7b.sh` | скачивание Qwen2.5-7B-Instruct Q4_K_M (~4.5 ГБ) на реальной флешке после growroot, проверка свободного места, рестарт оркестратора через хелпер |
| `/opt/usb-ai/profiler.py` | профиль ПК → `/run/hw_profile.json` |
| `/opt/usb-ai/orchestrator.py` | выбор режима по ОЗУ, запуск/супервизия `llama-server`, `/run/ai_mode.json` |
| `/opt/usb-ai/agent_sysadmin.py` | Агент №2 (autostart XFCE): LLM Function Calling или детерминированные правила → `/run/sysadmin_report.json` |
| `/opt/usb-ai/agent_assistant.py` | Агент №1: FastAPI на `127.0.0.1:8501`, API `/api/status`, `/api/report`, `/api/chat`, `/healthz` |
| `/opt/usb-ai/static/index.html` | чистый HTML/CSS/JS без CDN: 2 вкладки (чат; лог Агента №2 / Explainability) |
| `/etc/systemd/system/usb-ai-orchestrator.service` | сервис оркестратора (root, `Type=simple`, `Restart=on-failure`, старт при boot) |
| `/etc/systemd/system/usb-ai-assistant.service` | веб-сервис `uvicorn agent_assistant:app` (User=user, `127.0.0.1:8501`, `Restart=always`) |
| `/home/user/.config/autostart/usb-ai-sysadmin.desktop` | автозапуск Агента №2 после входа в XFCE |
| `/home/user/Desktop/ai-assistant.desktop` | ярлык «ИИ-Помощник» → `firefox-esr http://127.0.0.1:8501` (+ копия в «Рабочий стол», если есть) |
| `/etc/tmpfiles.d/usb-ai.conf` | создаёт `/run/usb-ai` (0755, user:user) |
| `/etc/sudoers.d/usb-ai` | `user ALL=(root) NOPASSWD: /opt/usb-ai/bin/usb-ai-root-helper` |

### 7.2. Логика оркестратора (`orchestrator.py`)

1. Запуск от root при boot → создаёт `/run/usb-ai/`, гарантирует `/run/sysadmin_report.json` и `/run/hw_profile.json` с владельцем `user` (0644), чтобы Агент №2 мог писать напрямую без root.
2. Вызывает `profiler.py` → `/run/hw_profile.json` (RAM МБ, CPU модель/ядра, GPU через `lspci`, батарея/тип устройства, разрешение экрана при наличии DISPLAY, интернет, ошибки прошивок из dmesg).
3. Проверяет CPU-флаги (`avx2`, `f16c`, `fma`, x86_64) для релизного бинарника.
4. Выбор режима:
   - **< 4096 МБ** → `fallback_rules`, `llama-server` не запускается (`status: skipped`);
   - **4096–8191 МБ** → `llm_local`, компактная модель, контекст 4096;
   - **≥ 8192 МБ** → `llm_local`, 7B (если в `models/` есть `*7b*.gguf`) иначе компактная;
   - нет AVX2/модели → `fallback_rules` с причиной (`unsupported_cpu`/`skipped`).
5. Запуск `llama-server`: `-m <model> --host 127.0.0.1 --port 8080 -c 4096 --jinja --alias <name> --no-webui -ngl 0 -t <threads>`, сброс привилегий до `user`, лог `/run/usb-ai/llama-server.log`, ожидание `/health` до 150 с.
6. `/run/ai_mode.json`: `mode`, `mode_label`, `ram_mb`, `model`, `model_class`, `model_path`, `context_size`, `threads`, `llama_server{status,url,health_url,pid,exit_code,detail}`, `cpu_compat`, `reason`, `fallback_from` (если был), `started_at`, `updated_at`.
7. Супервизия: при падении/неготовности `llama-server` — без бесконечного рестарта переключается в `fallback_rules` (`server.status: crashed/failed`, причина и хвост лога), продолжает работать как сервис.

### 7.3. Агент №2 — `agent_sysadmin.py`

- Запуск: XFCE autostart от `user` (есть DISPLAY/D-Bus). Ждёт появления `/run/hw_profile.json` и `/run/ai_mode.json`, обновляет профиль с разрешением экрана (пишет напрямую в `/run/hw_profile.json`, файл уже принадлежит `user`).
- **Белый список инструментов (жёсткая валидация аргументов, никакого произвольного shell/sudo bash):**
  1. `set_xfce_compositor(enabled: bool)` — `xfconf-query -c xfwm4 -p /general/use_compositing -s true|false`, затем проверка значения.
  2. `set_display_dpi(dpi: int)` — 72..240; `xfconf-query -c xsettings -p /Xft/DPI` = **`dpi` как обычное целое (96, 120, 144; -1 = авто)**, без умножения на 1024 — `xfsettingsd` сам умножает значение на 1024 при передаче в Xft/XSettings (проверено по исходникам `xfce4-settings`: `xfsettingsd/xsettings.c` и `dialogs/appearance-settings/main.c`); после записи — проверка считанного значения.
  3. `set_power_profile(mode: str)` — только `power-saver|balanced|performance`; вызов `sudo -n /opt/usb-ai/bin/usb-ai-root-helper power-profile <mode>` (PPD → cpufreq governor → маркер `/run/usb-ai/power_profile.json`).
  4. `check_missing_firmware()` — `sudo -n /opt/usb-ai/bin/usb-ai-root-helper firmware-check` (dmesg от root; работает при `dmesg_restrict=1`) → кэш `/run/usb-ai/firmware_issues.json` → живой `dmesg` от пользователя (fallback).
- **LLM-режим:** ждёт готовности `/health` до 120 с (и следит, не переключился ли оркестратор в fallback), затем `openai`-клиент на `http://127.0.0.1:8080/v1`, модель = alias из `ai_mode.json`, `tools=TOOLS_SCHEMA`, `tool_choice=auto`, `temperature=0`, `max_tokens=512`, таймаут 300 с. Выполняет все `tool_calls`, каждый шаг логирует. Если LLM не вернула `tool_calls`/ошибка/таймаут — детерминированные правила с пометкой причины.
- **`fallback_rules` (<4 ГБ или LLM недоступна):** те же функции по правилам:
  - композитор: OFF если ОЗУ < 4096 МБ или GPU виртуальный; иначе ON;
  - DPI: 144 при ширине ≥2560, 120 при ≥1920 или высоте ≥1440, иначе 96 (при неизвестном разрешении — 96);
  - питание: батарея → `power-saver`; сеть и ОЗУ <8192 → `balanced`; сеть и ОЗУ ≥8192 → `performance`;
  - всегда `check_missing_firmware`.
- **Отчёт `/run/sysadmin_report.json`** (прямая запись `open(..., "w")`, файл создан root с `chown user`): `generated_at`, `agent{id,name,path,decision_path,llm{used,source,endpoint,model,assistant_text,error}}`, `profile`, `mode`, `decisions[{step,reason,tool,arguments,result,source, tool_call_id?}]`, `summary`. Лог: `/run/usb-ai/sysadmin.log`.

### 7.4. Агент №1 — `agent_assistant.py` + `static/index.html`

- `GET /` — веб-интерфейс; `GET /api/status`; `GET /api/report`; `POST /api/chat`; `GET /healthz`.
- **Вкладка «Чат с помощником»:**
  - если `llama-server` доступен (`mode=llm_local`, health 200) — отвечает через локальную модель, контекст = сжатый отчёт Агента №2 (профиль, режим, действия), инструменты: `search_files(query)` (имена и содержимое текстовых файлов в `/home/user`, пропуск скрытых/тяжёлых каталогов, лимит 25), `read_text_file(path)` (строго внутри `/home/user`, ≤300 КБ, текстовые, возврат ≤8000 символов), `get_system_hint(topic)` (`system` / `wifi` / `vpn` — встроенные подсказки); до 3 раундов tool-calling;
  - если локальная LLM не запущена (`fallback_rules`) — честно сообщает, что модель не запущена, показывает поле **облачного API-ключа** (ключ, опционально base_url и модель; ключ не хранится на диске, передаётся только в запросе; облако вызывается через OpenAI-совместимый API с теми же локальными инструментами);
  - если local LLM запущена, но дала ошибку и ключ не введён — сообщение об ошибке + поле ключа.
- **Вкладка «Лог Агента №2 (Explainability)»:** карточки «Профиль ПК», «Режим работы и модель», «Агент №2 — журнал решений» (путь решения, модель/endpoint, пояснение LLM, ошибка), таймлайн «причина → инструмент(аргументы) → результат» с бейджами LLM/правила и ok/ошибка, полный JSON. Автообновление статуса каждые 5 с.
- UI: тёмная тема, адаптивный, без внешних CDN (работает офлайн), русский язык.

### 7.5. Планируемые тесты ИИ-модуля в QEMU

- **Тест 1: `-m 2048 -cpu max`** (2 ГБ ОЗУ): ожидается `fallback_rules`, `llama-server` не запущен (`skipped`), `/run/sysadmin_report.json` создан Агентом №2 по правилам, композитор XFCE отключён (`xfwm4 /general/use_compositing = false`), `http://127.0.0.1:8501` отвечает, чат возвращает честное сообщение + `need_api_key: true`.
- **Тест 2: `-m 6144 -cpu max`** (6 ГБ ОЗУ): ожидается `llm_local` с Qwen2.5-1.5B, `llama-server` поднялся (`/health` 200), Агент №2 отработал через LLM Function Calling и записал отчёт, Агент №1 отвечает в чате (через `/api/chat`). Для автозапуска сессии на время тестов временно включается автовход LightDM; в финальном образе автовход отключается (вход по паролю).
- Дополнительно: проверка `curl 127.0.0.1:8080/v1/models`, `/run/ai_mode.json`, логов `/run/usb-ai/*.log`, содержимого отчёта и UI (скриншот/страница).

---

## 8. Скрипты и файлы проекта

### 8.1. Рабочая папка (хост, C:)

| Путь | Назначение | Статус |
|---|---|---|
| `iso\debian-13.8.0-amd64-netinst.iso` | ISO установщика Debian 13.8.0 amd64 netinst | ✅ скачан, сумма проверена |
| `iso\SHA256SUMS` | контрольные суммы | ✅ |
| `build\install.amd\vmlinuz`, `initrd.gz` | ядро/initrd, извлечённые из ISO для `-kernel/-initrd` | ✅ |
| `build\portable.qcow2` | виртуальный диск установки (9.5 ГиБ, qcow2) | ⏳ ~6.53 ГБ (идёт установка) |
| `build\id_ed25519`, `.pub` | SSH-ключ сборки (root@guest, порт 2222) — будет отключён в финале | ✅ |
| `build\ai\qwen2.5-1.5b-instruct-q4_k_m.gguf` | компактная модель для `/opt/usb-ai/models/` | ✅ 1065.6 МиБ |
| `build\ai\llama-b13385-bin-ubuntu-x64.tar.gz` | архив llama.cpp b13385 (распаковать в `/opt/usb-ai/bin/` в госте) | ✅ 23.5 МБ |
| `ai\profiler.py`, `ai\orchestrator.py`, `ai\agent_sysadmin.py`, `ai\agent_assistant.py` | код ИИ-модуля | ✅ написаны |
| `ai\static\index.html` | веб-интерфейс | ✅ |
| `ai\bin\usb-ai-root-helper` | root-хелпер | ✅ |
| `ai\download_7b.sh` | скрипт загрузки 7B | ✅ |
| `ai\systemd\usb-ai-orchestrator.service`, `usb-ai-assistant.service` | systemd-юниты | ✅ |
| `ai\tmpfiles-usb-ai.conf`, `ai\autostart\usb-ai-sysadmin.desktop`, `ai\desktop\ai-assistant.desktop` | конфиги установки | ✅ |
| `scripts\http_server.py` | локальный HTTP-сервер (127.0.0.1:8000) для раздачи `preseed.cfg` установщику | ✅ запущен |
| `scripts\preseed.cfg` | preseed-конфиг установки (копия в `build\http\preseed.cfg`) | ✅ |
| `scripts\render_serial.py` | рендерер ANSI-экрана установщика из serial-лога | ✅ использован |
| `scripts\screendump.py`, `scripts\ppm2png.py` | снятие скриншота VGA через HMP-монитор и конвертация PPM→PNG | ✅ |
| `scripts\stage1-packages.sh` | пост-установка: пакеты, локали, раскладка, fstab, tmpfs, journald, zram, сеть, initramfs/grub | ⏳ ждёт SSH |
| `scripts\stage2-uefi.sh` | UEFI/BIOS загрузчики, проверка шима, ESP-флаг, проверка fstab/сети/сервисов | ⏳ ждёт SSH |
| `scripts\deploy-ai.sh` | развёртывание `/opt/usb-ai/` (venv, права, sudoers, systemd, autostart, ярлык) | ⏳ ждёт SSH |
| `logs\install-serial.log` | serial-лог установки | обновляется |
| `logs\qemu-install.out`, `logs\http.*`, `build\http\access.log` | прочие логи | — |
| `REPORT.md` | этот отчёт | обновляется |

### 8.2. Команда запуска установки (для истории)

```powershell
& "C:\Program Files\qemu\qemu-system-x86_64.exe" -machine pc -accel tcg,thread=multi -cpu max -smp 8 -m 4096 `
  -drive file=build\portable.qcow2,format=qcow2,media=disk,if=ide,cache=writeback `
  -cdrom iso\debian-13.8.0-amd64-netinst.iso -boot d `
  -kernel build\install.amd\vmlinuz -initrd build\install.amd\initrd.gz `
  -append "auto=true priority=critical url=http://10.0.2.2:8000/preseed.cfg console=ttyS0,115200n8" `
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device e1000,netdev=n0 `
  -vga std -display none -serial file:logs\install-serial.log -monitor tcp:127.0.0.1:4444,server,nowait
```

### 8.3. Preseed (ключевые параметры)

- Локаль `en_US.UTF-8`, доп. `ru_RU.UTF-8`; hostname `portable`; mirror `deb.debian.org`; contrib/non-free/non-free-firmware включены.
- Пользователь `user` / `portable` (weak password разрешён), группы: audio, cdrom, video, sudo, users, plugdev, netdev, lpadmin, scanner, bluetooth.
- Часовой пояс Europe/Moscow, UTC=true, NTP=true.
- Разметка: msdos label; expert recipe: 512 МБ fat32 `/boot/efi` (`$primary $bootable`) + 1000/9000/-1 ext4 `/`; `partman-efi/non_efi_system=true`.
- Пакеты: `tasksel/first=xfce-desktop`, `pkgsel/include`: openssh-server, sudo, curl, ca-certificates, htop, zram-tools, ntfs-3g, exfatprogs, cloud-initramfs-growroot.
- GRUB: `grub-installer/bootdev=/dev/sda`, `only_debian=true`.
- Конец установки: poweroff (`debian-installer/exit/poweroff=true`).
- Late command: кладёт публичный SSH-ключ сборки в `/root/.ssh/authorized_keys`, включает `PermitRootLogin yes` через `/etc/ssh/sshd_config.d/10-root.conf`, `systemctl enable ssh` (в финале будет удалено).

---

## 9. Учтённые замечания ревью (changelog)

### 9.1. Пять нюансов переносимых флешек
1. **grub-pc vs grub-efi-amd64-signed:** EFI-пакеты вынесены из общего `apt install` в отдельный этап `stage2-uefi.sh`; перед установкой выполняется `apt-get -s install` и анализ `Conflicts/Breaks/Depends`; `grub-pc-bin` в списке явно; BIOS-загрузчик ставится в MBR до и после EFI-пакетов (`grub-install --target=i386-pc --reinstall /dev/sda`); обе загрузки тестируются.
2. **Автовход + gnome-keyring:** автовход отключён (вход `user`/`portable`), `pam_gnome_keyring` разблокирует связку ключей при входе; (для тестов в QEMU автовход временно включается отдельным drop-in и удаляется в финале).
3. **Оптимизация под флешку:** fstab `noatime,commit=60` (корень), `noatime` для ESP; `/tmp` tmpfs 1G; journald `Storage=volatile`, `RuntimeMaxUse=100M`; zram (`ALGO=lz4`, `PERCENT=25`, `PRIORITY=100`, сервис включён); swap отсутствует.
4. **Чистка следов QEMU:** fstab только `UUID=`; `/etc/network/interfaces` только `lo`, `interfaces.d` в бэкап; NM `managed=true`; `networking.service` отключён; добавлены `firmware-amd-graphics`, `firmware-intel-graphics`, `firmware-intel-misc`, `firmware-mediatek`, microcode Intel/AMD.
5. **MBR + 0xEF + Secure Boot:** сознательно оставляем MBR ради старых BIOS; проверяем OVMF + Secure Boot; в рисках отмечено, что строгие корпоративные прошивки, требующие GPT, могут не загрузить MBR-диск с Secure Boot — тогда отключить Secure Boot/CSM.
6. **UEFI-флаг:** используются `--removable` и путь `\EFI\BOOT\BOOTX64.EFI`; SHA-256 проверяется против `shimx64.efi.signed` (и проверка, что это не `grubx64.efi`); при несовпадении — ручное копирование подписанного shim/GRUB из пакетов.

### 9.2. Четыре бага мультиагентного модуля
1. **Права на `/run/sysadmin_report.json`:** оркестратор (root) создаёт файлы в `/run` и отдаёт `user` (chown 0644); `agent_sysadmin` пишет напрямую `open(...,'w')` без временных файлов в `/run`; логи — в `/run/usb-ai/` (tmpfiles, владелец `user`). Пути JSON оставлены как в ТЗ (`/run/*.json`), а не перенесены в `/run/usb-ai/`.
2. **`dmesg` для user (`dmesg_restrict`):** ошибки прошивок собирает `profiler.py` от root при старте; инструмент `check_missing_firmware()` вызывает узкий root-хелпер `firmware-check` (свежий dmesg от root) и имеет кэш `/run/usb-ai/firmware_issues.json`.
3. **Гонка запуска `llama-server` и Агента №2:** `wait_llm_ready()` опрашивает `/health` до 120 с, проверяя статус в `/run/ai_mode.json`; при переключении оркестратора в fallback — сразу правила; при таймауте — fallback с записью причины.
4. **Совместимость со старыми CPU:** проверка флагов `avx2/f16c/fma` до запуска; при отсутствии — `fallback_rules` (`unsupported_cpu`); при падении/неготовности — `fallback_rules` (`crashed`/`failed`) с причиной, без бесконечного рестарта.

### 9.3. Два нюанса тестирования
1. В QEMU для ИИ-режима используется **`-cpu max`**, иначе `qemu64` не отдаёт AVX2/FMA/F16C и тест 6 ГБ ушёл бы в fallback.
2. Запись отчёта — **прямая**, без `report.json.tmp → os.replace` в `/run` (подтверждено: `write_report()` открывает существующий файл владельца `user` на запись).

### 9.4. Исправления по итогам второго ревью
1. **DPI в XFCE (критический баг — исправлено):** ранее `set_display_dpi()` писал в `/Xft/DPI` значение `dpi * 1024` (98304 для 96 DPI), что раздуло бы интерфейс в 1024 раза. Проверка по исходникам `xfce4-settings` подтвердила: в канале `xsettings` хранится **обычное целое DPI** (96/120/144, -1 = авто), а `xfsettingsd` умножает его на 1024 только при формировании XSettings/Xft-свойства (`num = CLAMP(num, ...) * 1024`). В `ai/agent_sysadmin.py` теперь пишется `dpi` напрямую, проверка `verified_dpi == dpi`. В отчёте/логе тул показывает `stored_value = dpi`.
2. **Запас места в образе (заложено на этап после stage1):** если `df -h /` после `stage1` покажет меньше ~2 ГБ свободного места, образ не «худеет» за счёт вырезания нужных пакетов, а виртуальный диск расширяется: `qemu-img resize build\portable.qcow2 12G`, затем при следующей загрузке `cloud-initramfs-growroot` растянет раздел 2 и ext4 до 12 ГиБ. На флешку >32 ГБ такой raw-образ (12 ГиБ) встанет нормально, а при первом старте на реальной флешке growroot ещё раз расширит корень на весь её объём. Если свободного места ≥2 ГБ — образ остаётся 9.5 ГиБ, как в исходном ТЗ.

### 9.5. Исправления по итогам прогона 17.12.2026
1. **tasksel в Debian 13:** `tasksel/first=xfce-desktop` не сработал (установился GNOME) → в `preseed.cfg` добавлено `pkgsel/run_tasksel boolean false`, а `task-xfce-desktop lightdm lightdm-gtk-greeter` перечислены в `pkgsel/include`; в `stage1` добавлены purge `gdm3`, `systemctl enable lightdm`, `/etc/lightdm/lightdm.conf.d/40-portable-session.conf` (`user-session=xfce`).
2. **`grub-install --reinstall`:** опция не поддерживается в Debian 13 → в `stage2-uefi.sh` заменено на `grub-install --target=i386-pc /dev/sda`.
3. **`cloud-initramfs-growroot` тянет только раздел** → добавлен `scripts/usb-growfs.service` (монтирует `/`, `resize2fs /dev/sda2`).
4. **Права на `/home/user/.config`:** после запуска скриптов от root XFCE не мог писать xfconf → `deploy-ai.sh` делает `chown -R user:user /home/user/.config /home/user/Desktop`.
5. **Экран/блокировка:** `light-locker` отключён (`~/.config/autostart/light-locker.desktop`, `Hidden=true`), как и в ТЗ-требовании «без блокировки при демонстрации».
6. **Скорость TCG:** промпты и схемы инструментов сокращены; `LLM_HTTP_TIMEOUT_S`: `agent_sysadmin` 900 с, `agent_assistant` 2400 с; в `static/index.html` добавлены `#report`, `?q=...&autorun=1`.

---

## 10. Что предстоит сделать (TODO)

> ✅ Все пункты 10.1–10.4 и сборка raw-образа (10.5) выполнены 17.12.2026 — фактические результаты, отличия и детали см. в разделе 13. Ниже оставлен исходный чек-лист как история.

### 10.1. Завершение установки и базовая настройка
- [ ] Дождаться окончания установки в QEMU (poweroff) — этап «Select and install software» → GRUB в MBR → `finish-install`.
- [ ] Запустить QEMU с `build\portable.qcow2` (BIOS, `-cpu max`, `-netdev user,hostfwd=tcp:127.0.0.1:2222-:22`, `-display none`, serial-лог).
- [ ] Проверить SSH-доступ: `ssh -i build\id_ed25519 -p 2222 -o StrictHostKeyChecking=no root@127.0.0.1 '...'`; проверить `df -h /`, `lsblk`, `sfdisk -l`, `fstab`, сеть, `bash -n` скриптов.
- [ ] Скопировать `stage1-packages.sh`, `stage2-uefi.sh`, `deploy-ai.sh` в `/root/`; выполнить `stage1-packages.sh` (пакеты, локали, раскладка, fstab/tmpfs/journald/zram, чистка сети, initramfs, grub). Проверить логи и `df -h`.
- [ ] **Проверка запаса места:** если после `stage1` свободно `< 2 ГБ` — расширить виртуальный диск: остановить QEMU, `qemu-img resize build\portable.qcow2 12G`, загрузить снова (growroot растянет раздел 2/ext4 на 12 ГиБ), проверить `df -h`. Если `>= 2 ГБ` — оставить 9.5 ГиБ.
- [ ] Выполнить `stage2-uefi.sh`: проверить вывод `apt-get -s`, состояние `grub-pc`/`grub-pc-bin` после установки EFI-пакетов, тип раздела 1 = `ef` + boot-флаг, установку `--bootloader-id=debian` и `--removable`, SHA-256 `BOOTX64.EFI` == shim, наличие `grub.cfg`, переустановку BIOS GRUB, итоговое состояние fstab/сети/сервисов.
- [ ] При необходимости поправить проблемы (например, если apt удалил `grub-pc` — убедиться, что `grub-pc-bin` на месте и BIOS-загрузка работает).

### 10.2. Развёртывание ИИ-модуля
- [ ] Создать каталоги в госте: `/opt/usb-ai/{bin,models,static}`, `/root/ai-stage`.
- [ ] `scp` на `127.0.0.1:2222`: `ai/*.py`, `ai/download_7b.sh`, `ai/static/index.html`, `ai/bin/usb-ai-root-helper` → `/opt/usb-ai/...`; `ai/systemd/*`, `ai/tmpfiles-usb-ai.conf`, `ai/autostart/*`, `ai/desktop/*` → `/root/ai-stage/`; `build\ai\qwen...gguf` → `/opt/usb-ai/models/`; `build\ai\llama...tar.gz` → `/root/ai-stage/llama.tar.gz`.
- [ ] В госте: `tar -xzf /root/ai-stage/llama.tar.gz -C /opt/usb-ai/bin --strip-components=1` (символьные ссылки сохраняются), удалить tar.
- [ ] Выполнить `/root/deploy-ai.sh` (apt: python3-venv/pip/pciutils/x11-xserver-utils/power-profiles-daemon/curl; venv + pip; права; sudoers; tmpfiles; systemd enable; autostart; ярлык; `ldd`/`llama-server --version`; smoke-test профайлера; `df -h`).
- [ ] Проверить свободное место `df -h /`; при нехватке — почистить (apt cache/lists уже чистятся, help-пакеты/логи) и повторить.

### 10.3. Тесты в QEMU
- [ ] **Тест 1 (`-m 2048 -cpu max`)**: временно включить автовход LightDM (`/etc/lightdm/lightdm.conf.d/50-autologin.conf`) → boot → дождаться `/run/sysadmin_report.json`: проверить `ai_mode.json` (`fallback_rules`, `llama_server.status=skipped`), `sysadmin_report.json` (профиль, режим, decisions по правилам), `xfconf-query -c xfwm4 -p /general/use_compositing` = `false` (от имени user в сессии), `curl 127.0.0.1:8501/api/status` и `/api/chat` (fallback-ответ + `need_api_key: true`), скриншот/проверка UI при желании.
- [ ] **Тест 2 (`-m 6144 -cpu max`)**: boot → `ai_mode.json` (`llm_local`, модель Qwen2.5-1.5B, `llama_server.status=running`, `/health` 200) → дождаться отчёта Агента №2: `agent.decision_path=llm_function_calling`, `llm.used=true`, decisions с `source=llm`, `ok=true`; проверить `/api/chat` (ответ локальной LLM на простой вопрос, например про ОЗУ/режим), `/api/status.llm_available=true`; при необходимости подстроить промпт/таймауты по реальному ответу Qwen2.5-1.5B.
- [ ] Проверить `llama-server` fallback-сценарий (по возможности): при отсутствии AVX2/ошибке — `fallback_rules` без рестарт-цикла (можно проверить симуляцией или юнит-тестом логики).
- [ ] **Базовые тесты загрузки (после всех изменений):**
  - [ ] legacy BIOS (SeaBIOS): загрузка до рабочего стола/SSH, `systemctl status usb-ai-*`, работа агентов;
  - [ ] UEFI (OVMF `edk2-x86_64-code.fd` + vars): загрузка через `EFI/BOOT/BOOTX64.EFI`, проверить `/sys/firmware/efi`;
  - [ ] UEFI + Secure Boot (`edk2-x86_64-secure-code.fd`): проверить `mokutil --sb-state` / efivars SecureBoot=1 и что shim→GRUB→ядро загрузились;
  - [ ] сохранение данных: создать файл в `/home/user` → reboot → файл на месте;
  - [ ] авторастягивание: копия qcow2 → `qemu-img resize` до 24 ГБ → boot → `df -h`, `lsblk` (корень ~23 ГБ);
  - [ ] проверить отсутствие ошибок в логах (`journalctl` volatile — смотреть в сессии; `/run/usb-ai/*.log`), состояние fstab/сети, раскладку/локаль.

### 10.4. Финализация образа
- [ ] Удалить тестовый автовход LightDM (`/etc/lightdm/lightdm.conf.d/50-autologin.conf`), вернуть вход по паролю.
- [ ] Отключить сборный root-SSH: удалить `/root/.ssh/authorized_keys` (и `/etc/ssh/sshd_config.d/10-root.conf`), `systemctl restart ssh`; убедиться, что вход `user`/`portable` работает (через консоль/тест).
- [ ] Почистить: `apt-get clean`, `/var/lib/apt/lists/*` (уже), временные файлы `/root/ai-stage`, `/root/stage*.sh` (опционально оставить для отладки? лучше убрать), `/tmp/*`, история shell, логи в `/var/log` (volatile и так в RAM), `/root/interfaces.qemu.bak` и бэкапы сети.
- [ ] `sync`, корректное выключение `poweroff`.
- [ ] При желании — контрольная загрузка после чистки (BIOS или UEFI) + проверка, что сервисы поднимаются и веб отвечает.

### 10.5. Сборка raw-образа и запись на флешку (завтра)
- [ ] `qemu-img convert -O raw build\portable.qcow2 build\usb-linux.img` (на C:, временные файлы остаются на C:; **L: не трогаем**), проверить размер = 10 200 547 328 байт (9.5 ГиБ) либо 12 ГиБ, если диск расширялся на этапе 10.1, при желании SHA-256.
- [ ] Подготовить `README.md` (как записать: Rufus в режиме dd / balenaEtcher / Win32DiskImager; boot-menu F12/F11/F9/F8/Esc; логин `user`/`portable`; смена пароля; Secure Boot: если не грузится — отключить; сервисы/порты; как запустить `download_7b.sh`; как клонировать образ на другую флешку).
- [ ] Завтра: пользователь подключает флешку >32 ГБ → показать модель/объём/букву, сверить, что это не C:/D:/L:, подтвердить стирание → запуск с правами администратора (UAC) → запись образа побайтово (`dd`/Rufus dd) → извлечение → проверка загрузки на реальном ПК (BIOS и UEFI, если возможно).
- [ ] После первого старта на реальной флешке проверить `df -h` (growroot отработал), работу Wi-Fi/VPN/офиса, агентов, ярлык «ИИ-Помощник»; при желании запустить `/opt/usb-ai/download_7b.sh` (на ПК с ≥8 ГБ ОЗУ для 7B).

---

## 11. Риски и ограничения

- **Скорость QEMU:** TCG (без WHPX) — установка и тесты медленные; LLM-инференс 1.5B под TCG: ~0,4–0,5 ток/с генерации, запрос Агента №2 ~597 с, чат ~227 с (с KV-кэшем). Поэтому таймауты в коде увеличены: 900 с на запрос Агента №2, 2400 с на чат; на реальном ПК с AVX2 будет в десятки раз быстрее.
- **32-битные ПК** не поддерживаются (подтверждено, что старые ПК 64-битные); Debian 13 amd64 требует x86-64; для процессоров без AVX2 (старые Core 2 Duo и т.п.) LLM автоматически отключается → `fallback_rules`.
- **MBR + Secure Boot:** некоторые строгие корпоративные UEFI требуют GPT; в этом случае поможет отключение Secure Boot или загрузка через CSM/Legacy.
- **Wi-Fi:** редкие Broadcom могут потребовать `broadcom-sta-dkms` (не установлен; при необходимости добавим; под Secure Boot DKMS-модули потребуют MOK-подписи).
- **Флешка:** должна быть честной по объёму (проверить H2testw при сомнениях), желательно USB 3.0; запись образа уничтожит все данные на ней.
- **Windows:** перед загрузкой с флешки на рабочем ПК желательно завершить Windows полностью (не гибернировать) и при необходимости отключить Fast Startup; загрузка с USB должна быть разрешена в BIOS (иначе политика организации).
- **`commit=60` и volatile journal:** логи не сохраняются между перезагрузками (осознанный выбор для ресурса флешки); при сбое питания возможна потеря последних до ~60 с метаданных ext4 (данные приложения сбрасываются по fsync/умолчанию 30 с? — приемлемо для переносной системы; параметр можно поменять в fstab).
- **Облачный API-ключ:** вводится пользователем в UI и не сохраняется на диске; для работы нужен интернет; локальная модель работает офлайн.
- **L: и загрузчик Windows:** не затрагиваются; все изменения — внутри файлов в рабочей папке на C: (и в будущем — на самой флешке при записи).

---

## 12. Полезные команды (шпаргалка)

```powershell
# SSH в гостя (из рабочей папки)
ssh -i build\id_ed25519 -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL root@127.0.0.1 "df -h /; cat /run/ai_mode.json"

# Копирование файлов в гостя
scp -i build\id_ed25519 -P 2222 -o StrictHostKeyChecking=no build\ai\qwen2.5-1.5b-instruct-q4_k_m.gguf root@127.0.0.1:/opt/usb-ai/models/

# Скриншот VGA-экрана QEMU (монитор на 4444, путь без пробелов через 8.3)
python scripts\screendump.py 4444 "C:/Users/V/DOCUME~1/OPENCO~1/LINUXU~1/logs/screen.ppm"
python scripts\ppm2png.py logs\screen.ppm logs\screen.png

# Рендер serial-экрана установщика
python scripts\render_serial.py logs\install-serial.log 80 25

# Просмотр QEMU-экрана/логов
Get-Content logs\install-serial.log -Tail 20
```

Внутри гостя (root):
```bash
df -hT /; lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT; sfdisk -l /dev/sda; cat /etc/fstab
cat /run/ai_mode.json; cat /run/sysadmin_report.json
curl -s http://127.0.0.1:8501/api/status | python3 -m json.tool
curl -s -X POST http://127.0.0.1:8501/api/chat -H 'Content-Type: application/json' -d '{"message":"Привет! Какое у меня железо и режим ИИ?"}' | python3 -m json.tool
xu=$(id -u user); sudo -u user DISPLAY=:0 XAUTHORITY=$(ls /run/user/$xu/xauth* 2>/dev/null | head -1) xfconf-query -c xfwm4 -p /general/use_compositing
systemctl status usb-ai-orchestrator usb-ai-assistant --no-pager
journalctl -b -u usb-ai-orchestrator --no-pager | tail -n 50
```

---

## 13. День 2 (17.12.2026): результаты, тесты и финализация

### 13.1. Инциденты и исправления
- Установка Debian была прервана на 89% этапа finish-install, но образ загрузился, SSH-ключ уже был установлен; дальнейшая настройка выполнена через SSH.
- tasksel установил **GNOME** вместо XFCE → `apt-get purge gnome gnome-core task-* && apt-get autoremove --purge -y` (198 пакетов), `gdm3` удалён, XFCE/LightDM установлены явно; `preseed.cfg` исправлен (см. 9.5).
- Образ расширен `qemu-img resize build/portable.qcow2 12G`; growroot расширил только раздел, ФС осталась 9.5G → вручную `resize2fs /dev/sda2`; добавлен и включён `usb-growfs.service`.
- `stage2-uefi.sh`: убран `--reinstall`; `grub-install --target=i386-pc /dev/sda` выполнен вручную; ESP — раздел 1 (487 МБ, тип `ef`, bootable); `EFI/BOOT/BOOTX64.EFI` sha256 `e103c5d02657879f141b086ed703584d28bb9e2721b423333be085ee1b4d397b` == `/usr/lib/shim/shimx64.efi.signed`; также установлен `/boot/efi/EFI/debian`.
- `deploy-ai.sh`: venv (`fastapi uvicorn openai psutil requests`), llama.cpp b13385 (`llama-server --version` = `1.2.0-dev (build 13385)`) в `/opt/usb-ai/bin`, модель Qwen2.5-1.5B Q4_K_M в `models/`, sudoers только на `usb-ai-root-helper`, tmpfiles `/run/usb-ai`, systemd-юниты enabled, autostart Агента №2, ярлык `~/Desktop/ai-assistant.desktop`; отключён `light-locker`, исправлены права `/home/user/.config`.
- ИИ-модуль: сокращены промпты и схемы инструментов, таймауты `agent_sysadmin` 900 с, `agent_assistant` 2400 с; в `static/index.html` добавлены `#report` и `?q=...&autorun=1` (демо/автотесты). Причина: в QEMU TCG запрос Qwen2.5-1.5B с промптом ~520–600 токенов занимает 4–10 минут.
- Временный автовход LightDM (`/etc/lightdm/lightdm.conf.d/50-autologin.conf`) удалён при финализации; оставлен `40-portable-session.conf` (`user-session=xfce`).

### 13.2. Результаты тестов (QEMU 11.1, TCG, `-cpu max`)

| Тест | Условия | Результат |
|---|---|---|
| 2 ГБ ОЗУ | `-m 2048` | ✅ `ai_mode=fallback_rules` (ОЗУ 1970 МБ, `llama-server` skipped); Агент №2 — 4 детерминированных шага, все ok; `xfwm4 use_compositing=false`; DPI 96; `/api/status` = fallback_rules; `/api/chat` — честный отказ + `need_api_key: true`. Скриншот: `docs/screenshots/test2g-desktop.png`. |
| 6 ГБ ОЗУ, Агент №2 | `-m 6144` | ✅ `llm_local` (ОЗУ 5928 МБ, `qwen2.5-1.5b-instruct-q4_k_m`, `llama-server` running, `/health` 200); `decision_path=llm_function_calling`, `llm.used=true`; 4 шага `[llm]` все ok: `set_power_profile(balanced)`, `set_xfce_compositor(false)`, `set_display_dpi(96)` (verified=96), `check_missing_firmware()` (0 ошибок). Время LLM: **596,9 с** (prompt 426,6 с / 524 ток = 1,23 ток/с; eval 170,3 с / 84 ток = 0,49 ток/с). Скриншот Explainability: `docs/screenshots/report-ui4.png`. |
| Падение llama-server | `kill -9` в `llm_local` | ✅ `ai_mode` → `fallback_rules`, server `crashed` (exit_code -9), Агент №2 отработал по правилам. |
| Чат Агента №1 | 6 ГБ, Firefox в госте, `?q=...&autorun=1` | ✅ Ответ локальной Qwen2.5-1.5B: «RAM 5928 MB; CPU QEMU TCG CPU version 2.5+; Device desktop; Screen 1280x800; режим llm_local, модель qwen2.5-1.5b-instruct-q4_k_m». Время: **227,05 с** (prompt 1 ток за 2,07 с — 512 из 513 токенов взяты из KV-кэша после первого запроса, отменённого по таймауту 600 с, `LLM_HTTP_TIMEOUT_S` увеличен до 2400 с; eval 94 ток за 225 с = 0,41 ток/с). Без кэша в TCG ~7–9 мин на промпт + ~3–4 мин на ответ. Скриншот: `docs/screenshots/chat-answer.png`. |
| Сохранение данных | файл `/home/user/persist-test.txt` | ✅ сохранился после `poweroff` и загрузок BIOS, UEFI, Secure Boot. |
| UEFI (OVMF) | `edk2-x86_64-code.fd` + vars copy, pflash, `-machine pc`, 4 ГБ | ✅ `/sys/firmware/efi` есть, `BootCurrent=Boot0001 UEFI QEMU HARDDISK`, загрузка через shim; `ai_mode=fallback_rules` (ОЗУ 3912 МБ). |
| UEFI Secure Boot | `edk2-x86_64-secure-code.fd` + `OVMF_VARS_4M.ms.fd` (ключи Microsoft), `-machine q35,smm=on`, `-global driver=cfi.pflash01,property=secure,value=on`, 4 ГБ | ✅ `mokutil --sb-state` = **SecureBoot enabled**; `/sys/kernel/security/lockdown` = `[none] integrity`; dmesg: `secureboot: Secure boot enabled`, `Kernel is locked down from EFI Secure Boot`, `integrity: Loaded X.509 cert 'Debian Secure Boot CA'`; `systemctl --failed` пусто. |
| Growroot | копия `build/test-grow.qcow2`, `qemu-img resize 24G`, BIOS 4 ГБ | ✅ `sda=24G`, `sda2=23,5G`, `df / = 24G` (доступно 15G), `usb-growfs.service` active (Finished ~2 с). Копия удалена. |

Замечания по Secure Boot: с `-machine pc` прошивка secure-code зависает до инициализации дисплея (нужен `q35,smm=on`); с пустым шаблоном vars (`edk2-i386-vars.fd`) платформа в Setup Mode → `SecureBoot disabled`. Для теста в гостя временно ставился пакет `ovmf` (из него взят `OVMF_VARS_4M.ms.fd`), при финализации удалён.

Артефакты: `docs/test-results/summary.json`, `sysadmin_report.json`, `ai_mode.json`, `hw_profile.json`, `sysadmin.log`, `llama-server.log`; скриншоты: `docs/screenshots/report-ui4.png`, `chat-answer.png`, `test2g-desktop.png`.

### 13.3. Финализация образа и raw-образ
- Удалены: `50-autologin.conf`, `/root/.ssh/authorized_keys`, `/etc/ssh/sshd_config.d/10-root.conf` (root SSH отключён, `ssh` перезапущен), тестовые файлы `/root` (ai-stage, stage*, deploy-ai*, скрипты, логи), `/home/user/persist-test.txt`, история shell; удалён пакет `ovmf` (autoremove), `apt-get clean`, очищены `/var/lib/apt/lists/*`, `/tmp/*`.
- Остался старый пакет ядра `linux-image-6.12.117+deb13-amd64` (autoremove его не тронул, т.к. не помечен auto); активное ядро `6.12.122+deb13-amd64`. Свободно на корне 3,0G из 12G.
- `/opt/usb-ai` = 1,2G; ярлык `~/Desktop/ai-assistant.desktop`, autostart `usb-ai-sysadmin.desktop`, `light-locker` скрыт; `user`/`portable` — вход по паролю.
- `sync`, `poweroff`. Raw-образ: `build/usb-linux.img` — **12 ГиБ (12 884 901 888 байт)**, SHA-256 `9a7240886b58e2874eaac0b0a9515930702b1f334f5da9dcdb7514c3f1edc71a`.

### 13.4. Репозиторий, презентация, флешка
- Публичный репозиторий: **https://github.com/Fanyfan1/usb-ai-portable-linux** — актуальные `image-build/` (скрипты, preseed, usb-growfs.service, finalize.sh), `usb-ai/` (код модуля), `docs/` (презентация, скриншоты, результаты тестов), `REPORT.md`, `README.md`, `DEMO.md`.
- Презентация `presentation/USB_AI_OS_presentation.pptx` (10 слайдов): слайды 6–7 заполнены реальными замерами и скриншотами (`scripts/update_pptx_results.py`, `presentation/results.json`); PDF/PNG-превью — `presentation/preview/` и `repo/docs/presentation/`. Футер слайда 1: «Ссылка на видео будет вставлена завтра» — заменить после записи видео пользователем.
- Бэкап данных флешки: `backup/flash_Kingston_2026-12-17/` (фильм 10 154 895 949 байт, SHA-256 совпал). Флешка: Kingston DataTraveler 3.0, 57,73 ГБ (Disk 2, `E:`).
- Запись raw-образа на флешку (`\\.\PhysicalDrive2`) **выполнена** (`scripts/write_flash.ps1`, запуск с правами администратора через UAC): `mountvol /N` → `diskpart clean` → запись байтов [512..end] (без MBR, чтобы Windows не монтировал новые разделы) → контрольное чтение и сверка SHA-256 [512..end] (`51466de1…606c` — совпал) → запись MBR (512 байт, сигнатура `55aa`) последней → `mountvol /E`. Записано 12 884 901 376 байт за 1183 с (~10,4 МБ/с), сверка на чтении ~77 МБ/с. Диск 2 после записи: MBR, раздел 1 — 487 МБ FAT32 (E:, active), раздел 2 — 11,5 ГиБ ext4; `L:` не тронут. Примечание: первые попытки падали (`Dismount-Volume` отсутствует в PS 5.1; Windows монтировал новые разделы после записи MBR в первом блоке и блокировал дальнейшую запись) — отсюда стратегия «MBR последним». После записи — первый старт на реальном ПК и проверка `df -h` (~57 ГБ после growroot + usb-growfs).

---
