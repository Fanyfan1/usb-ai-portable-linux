# Сценарий видеодемонстрации прототипа

> **Ссылка на видео (публичная, без авторизации):** `Ссылка на видео будет вставлена завтра`
>
> Рекомендуемая длительность: 5–8 минут. Запись экрана + голосовые пояснения.
> Показываем два запуска: **2 ГБ ОЗУ (`fallback_rules`)** и **6 ГБ ОЗУ (`llm_local` + Агент №2 через LLM)**,
> работу Агента №2, вкладку Explainability и чат Агента №1.

---

## 0. Подготовка к записи

1. Образ: `build\portable.qcow2` (после сборки; в репозитории образ не хранится — см. `image-build/README.md`).
2. Убедитесь, что порт `2222` и `8501`/`8080` свободны, QEMU не запущен.
3. Для удобного управления из терминала гость доступен по SSH (только на время записи; в финале отладочный ключ удаляется):
   ```powershell
   ssh -i build\id_ed25519 -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL root@127.0.0.1
   ```
4. Запись экрана: OBS / Xbox Game Bar (Win+G) / PowerPoint Screen Recording. Окно QEMU — `-display gtk` (или `-display sdl`), разрешение 1280×800 (по умолчанию std VGA).
5. **Не показывать в кадре:** токены GitHub, приватные ключи, облачные API-ключи (в поле ключа — пусто или звёздочки).

---

## 1. Вступление (30–40 с)

Что показать: рабочий стол XFCE после загрузки, ярлык **«ИИ-Помощник»**, можно быстро открыть терминал.

Что сказать:
- «Это переносимая Linux-система Debian 13 XFCE на загрузочной флешке: грузится на старых BIOS и современных UEFI/Secure Boot, сохраняет файлы, автоматически растягивает раздел на флешке >32 ГБ».
- «Внутри — мультиагентный модуль `/opt/usb-ai/` без Docker: оркестратор, профайлер железа, локальный llama.cpp с Qwen2.5-1.5B, Агент №2 „Системный адаптер“ и Агент №1 „Помощник пользователя“ с веб-интерфейсом».
- «Сейчас покажу два сценария: ПК с 2 ГБ ОЗУ — режим `fallback_rules`; ПК с 6 ГБ ОЗУ — локальная LLM и Function Calling».

---

## 2. Запуск №1 — 2 ГБ ОЗУ (`fallback_rules`)

### Запуск QEMU (PowerShell, из корня проекта)

```powershell
& "C:\Program Files\qemu\qemu-system-x86_64.exe" -machine pc -accel tcg,thread=multi -cpu max -smp 4 -m 2048 `
  -drive file=build\portable.qcow2,format=qcow2,media=disk,if=ide,cache=writeback `
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device e1000,netdev=n0 `
  -vga std -display gtk
```

> Если на реальном ПК/в VirtualBox — просто ограничьте память ВМ до 2048 МБ. В QEMU обязателен `-cpu max` (иначе нет AVX2, но для 2 ГБ это не важно — режим всё равно fallback).

### Что показать на экране

1. Загрузка: меню GRUB → рабочий стол XFCE → вход `user` / `portable` (можно показать окно входа LightDM).
2. Терминал (или по SSH с хоста):
   ```bash
   cat /run/hw_profile.json | python3 -m json.tool | head -n 40
   cat /run/ai_mode.json | python3 -m json.tool
   cat /run/sysadmin_report.json | python3 -m json.tool
   xfconf-query -c xfwm4 -p /general/use_compositing
   pgrep -a llama-server || echo "llama-server не запущен — fallback_rules"
   ```
   Ожидается:
   - `/run/hw_profile.json`: `ram_mb` ≈ 1900–2000, CPU, GPU, `device_type: desktop`, `missing_firmware`;
   - `/run/ai_mode.json`: `"mode": "fallback_rules"`, `"llama_server": {"status": "skipped", ...}`, причина `ОЗУ ... < 4096 МБ`;
   - `/run/sysadmin_report.json`: `agent.decision_path: deterministic_rules`, `decisions` с `source: rules` и `ok: true` (композитор `enabled:false`, DPI 96, power-profile `balanced`, проверка прошивок);
   - `xfconf-query ... use_compositing` → `false` (композитор XFCE отключён);
   - `llama-server` не запущен.
3. Открыть ярлык **«ИИ-Помощник»** (или `firefox-esr http://127.0.0.1:8501`):
   - в шапке бейджи: `Режим: fallback_rules`, `ОЗУ ... МБ`, `llama-server: offline`;
   - вкладка **«Чат с помощником»**: написать «Привет! Как подключить Wi-Fi?» → помощник честно отвечает, что локальная LLM не запущена (режим `fallback_rules`, ОЗУ < 4 ГБ), и предлагает поле **«Облачный API-ключ»** (показать поле, не вводить ключ);
   - вкладка **«Лог Агента №2 · Explainability»**: показать карточки «Профиль ПК» (ОЗУ, CPU, GPU, тип устройства, экран, интернет, прошивки), «Режим работы и модель», «Агент №2 — журнал решений» и таймлайн шагов «причина → инструмент → результат» с бейджами «детерминированные правила».

Что сказать:
- «При 2 ГБ ОЗУ оркестратор сознательно не поднимает llama-server — экономия памяти; Агент №2 применяет те же безопасные инструменты по детерминированным правилам: отключает композитор, выставляет DPI, выбирает профиль питания, проверяет прошивки».
- «Агент №1 честно сообщает, что локальная модель не запущена, и предлагает облачный API-ключ».

Закрыть QEMU (выключить гостя из меню XFCE или `sudo poweroff` в терминале).

---

## 3. Запуск №2 — 6 ГБ ОЗУ (`llm_local` + Function Calling)

### Запуск QEMU

```powershell
& "C:\Program Files\qemu\qemu-system-x86_64.exe" -machine pc -accel tcg,thread=multi -cpu max -smp 8 -m 6144 `
  -drive file=build\portable.qcow2,format=qcow2,media=disk,if=ide,cache=writeback `
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device e1000,netdev=n0 `
  -vga std -display gtk
```

> `-cpu max` обязателен: с `-cpu qemu64` нет AVX2/FMA/F16C, и оркестратор уйдёт в `fallback_rules` (это тоже можно показать как защитную реакцию на старый CPU).

### Что показать

1. Загрузка → вход `user` / `portable` → рабочий стол XFCE (композитор включён, т.к. ОЗУ ≥ 4 ГБ).
2. Подождать 10–40 с (модель загружается в память — под TCG медленнее; Агент №2 сам ждёт `/health` до 120 с), затем в терминале:
   ```bash
   cat /run/ai_mode.json | python3 -m json.tool
   curl -s http://127.0.0.1:8080/v1/models | python3 -m json.tool
   systemctl status usb-ai-orchestrator usb-ai-assistant --no-pager
   cat /run/sysadmin_report.json | python3 -m json.tool
   tail -n 30 /run/usb-ai/sysadmin.log
   ```
   Ожидается:
   - `/run/ai_mode.json`: `"mode": "llm_local"`, `"model": "qwen2.5-1.5b-instruct-q4_k_m"`, `"model_class": "1.5B"`, `"context_size": 4096`, `"llama_server": {"status": "running", "url": "http://127.0.0.1:8080/v1", "pid": ...}`, причина `ОЗУ ... МБ (4096–8191 МБ): запускается ...`;
   - `/v1/models` содержит alias модели;
   - `/run/sysadmin_report.json`: `agent.decision_path: "llm_function_calling"`, `agent.llm.used: true`, `agent.llm.model`, `agent.llm.assistant_text` (пояснение модели), `decisions` с `source: "llm"` (вызовы `set_xfce_compositor`, `set_display_dpi`, `set_power_profile`, `check_missing_firmware`), `ok: true`;
   - в `sysadmin.log` видно `LLM ответила: tool_calls=...`.
3. Открыть **«ИИ-Помощник»** (`http://127.0.0.1:8501`):
   - бейджи: `LLM: локальная`, `ОЗУ ~5800 МБ`, `qwen2.5-1.5b-instruct-q4_k_m · 1.5B`, `llama-server: online`;
   - вкладка **«Чат с помощником»**: спросить «Привет! Какое у меня железо и какой режим ИИ выбран?» → локальная Qwen2.5-1.5B отвечает с учётом контекста отчёта (ОЗУ, CPU, модель, режим). Второй вопрос: «Как настроить VPN?» или «Найди мои документы» — можно показать вызов инструмента (раскрывающийся блок «Вызванные инструменты»). Учесть: под TCG ответ может занимать десятки секунд — не торопиться.
   - вкладка **«Лог Агента №2 · Explainability»**: карточка «Путь решения: LLM Function Calling», `LLM ответила`, пояснение LLM, таймлайн шагов с бейджами **LLM Function Calling**, раскрыть JSON результата инструмента, внизу полный JSON отчёта.
4. (Опционально, 10–15 с) Показать, что агент реально применил настройки: `xfconf-query -c xfwm4 -p /general/use_compositing` → `true`, `xfconf-query -c xsettings -p /Xft/DPI` → `96`, `/run/usb-ai/power_profile.json`, `firmware_issues.json`.

Что сказать:
- «Оркестратор увидел ≥4 ГБ ОЗУ, проверил AVX2/FMA/F16C, поднял llama-server с Qwen2.5-1.5B Q4_K_M и контекстом 4096».
- «Агент №2 дождался готовности `/health`, отправил профиль ПК в модель с описанием четырёх безопасных инструментов, получил tool calls, выполнил их через белый список (xfconf-query, узкий root-хелпер) и записал объяснимый отчёт: причина → инструмент → результат».
- «Агент №1 — лёгкий FastAPI-интерфейс: чат со знанием отчёта Агента №2 и вкладка Explainability для жюри; в офлайне работает через локальную модель, без неё — честно предлагает облачный ключ».

---

## 4. (Опционально) Дополнительные кадры для видео

- `df -h /` и `lsblk` — показать, что корень занимает весь объём флешки/образа (после growroot).
- Ярлык на рабочем столе `ai-assistant.desktop`, открытие в Firefox.
- LibreOffice / Firefox — подтверждение офисного и браузерного окружения.
- `systemctl status usb-ai-orchestrator usb-ai-assistant` — сервисы активны.
- Кратко: «На реальной флешке >32 ГБ при первом старте growroot расширяет корень; 7B-модель ставится скриптом `/opt/usb-ai/download_7b.sh` на ПК с ≥8 ГБ ОЗУ».

## 5. Заключение (15–20 с)

- Итоги: переносимая система + офлайн ИИ-агенты + объяснимость + безопасность (белый список инструментов, без произвольного sudo) + работа на слабых ПК (fallback).
- Ссылки: репозиторий https://github.com/Fanyfan1/usb-ai-portable-linux, `REPORT.md`, видео загружено публично без авторизации.

---

## Чек-лист после записи

- [ ] Видео загружено на публичный хостинг (YouTube/Rutube/Яндекс Диск/VK Видео) с доступом **без авторизации**.
- [ ] Ссылка вставлена в этот файл, в `README.md` и в `REPORT.md` (раздел «Ссылки»).
- [ ] В кадре нет токенов, ключей и приватных данных.
- [ ] Ссылка на репозиторий вставлена в `README.md` / `REPORT.md`.
