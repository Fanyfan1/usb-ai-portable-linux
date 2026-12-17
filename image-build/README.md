# Сборка образа флешки с нуля

Воспроизводимая инструкция: как из ISO Debian 13 и исходников этого репозитория получить
`usb-linux.img` (raw-образ флешки 12 ГиБ, BIOS + UEFI/Secure Boot) с мультиагентным модулем
`/opt/usb-ai/`.

Окружение, в котором собиралось: Windows 10/11, QEMU 11.1 (`C:\Program Files\qemu`),
Python 3.13, Git, OpenSSH-клиент, без прав администратора. Подойдёт и Linux-хост
(замените `C:\Program Files\qemu\qemu-system-x86_64.exe` на `qemu-system-x86_64`).

## 1. Скачать компоненты

```powershell
New-Item -ItemType Directory -Force -Path iso,build\ai,build\http,build\install.amd | Out-Null

# Debian 13.8.0 netinst (758 МБ) + контрольная сумма
curl.exe -L --fail -o iso\debian-13.8.0-amd64-netinst.iso `
  https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/debian-13.8.0-amd64-netinst.iso
curl.exe -L --fail -o iso\SHA256SUMS https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/SHA256SUMS
Get-FileHash iso\debian-13.8.0-amd64-netinst.iso -Algorithm SHA256   # сверить с SHA256SUMS

# Ядро и initrd для установщика
tar -xf iso\debian-13.8.0-amd64-netinst.iso -C build install.amd/vmlinuz install.amd/initrd.gz

# llama.cpp b13385 (Linux x64, ~23.5 МБ) - внутри llama-server и .so
curl.exe -L --fail -o build\ai\llama-b13385-bin-ubuntu-x64.tar.gz `
  https://github.com/ggml-org/llama.cpp/releases/download/b13385/llama-b13385-bin-ubuntu-x64.tar.gz

# Компактная модель Qwen2.5-1.5B-Instruct Q4_K_M (~1.04 ГиБ)
curl.exe -L --fail -o build\ai\qwen2.5-1.5b-instruct-q4_k_m.gguf `
  https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf
```

> 7B-модель в образ **не** скачивается — только скрипт `usb-ai/download_7b.sh` (запускается на реальной флешке после growroot).

## 2. Установка Debian в QEMU (автоматическая, preseed)

```powershell
# SSH-ключ сборки (используется только на время настройки, в финале удаляется из образа)
ssh-keygen -t ed25519 -N '""' -C portable-build -f build\id_ed25519
# публичную часть ключа вставить в image-build/preseed.cfg (строка preseed/late_command, authorized_keys)

Copy-Item preseed.cfg build\http\preseed.cfg -Force
Start-Process python -ArgumentList 'image-build\http_server.py','build\http','8000' -WindowStyle Hidden

& "C:\Program Files\qemu\qemu-img.exe" create -f qcow2 build\portable.qcow2 9728M

& "C:\Program Files\qemu\qemu-system-x86_64.exe" -machine pc -accel tcg,thread=multi -cpu max -smp 8 -m 4096 `
  -drive file=build\portable.qcow2,format=qcow2,media=disk,if=ide,cache=writeback `
  -cdrom iso\debian-13.8.0-amd64-netinst.iso -boot d `
  -kernel build\install.amd\vmlinuz -initrd build\install.amd\initrd.gz `
  -append "auto=true priority=critical url=http://10.0.2.2:8000/preseed.cfg console=ttyS0,115200n8" `
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device e1000,netdev=n0 `
  -vga std -display none -serial file:logs\install-serial.log -monitor tcp:127.0.0.1:4444,server,nowait
```

Установщик по preseed: MBR, 512 МБ FAT32 `/boot/efi`, ext4 `/`, XFCE, SSH, пользователь
`user`/`portable`, в конце — `poweroff`. Прогресс можно смотреть через `tools/render_serial.py`
(ANSI-рендер serial-лога) и `tools/screendump.py` + `tools/ppm2png.py` (скриншот VGA).
Без аппаратного ускорения (TCG) установка занимает ~1.5–2 часа.

## 3. Пост-настройка (SSH в загруженный образ)

Запустить образ в BIOS-режиме с пробросом SSH:

```powershell
& "C:\Program Files\qemu\qemu-system-x86_64.exe" -machine pc -accel tcg,thread=multi -cpu max -smp 8 -m 4096 `
  -drive file=build\portable.qcow2,format=qcow2,media=disk,if=ide,cache=writeback `
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 -device e1000,netdev=n0 `
  -vga std -display none -serial file:logs\boot-bios-serial.log -monitor tcp:127.0.0.1:4444,server,nowait
```

```powershell
ssh -i build\id_ed25519 -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=NUL root@127.0.0.1 "df -hT /; lsblk"
scp -i build\id_ed25519 -P 2222 -o StrictHostKeyChecking=no image-build\stage1-packages.sh image-build\stage2-uefi.sh image-build\deploy-ai.sh root@127.0.0.1:/root/
```

В гостях (root):

```bash
bash /root/stage1-packages.sh    # софт, локали/раскладка, fstab(noatime,commit=60), /tmp tmpfs, zram, journald volatile, очистка сети, initramfs, update-grub
df -hT /                         # если свободно < 2 ГБ — см. примечание ниже
bash /root/stage2-uefi.sh        # grub-pc-bin + grub-efi-amd64-signed/shim-signed, MBR GRUB + ESP --removable, SHA-256 BOOTX64.EFI == shim
```

> **Если после stage1 свободно < 2 ГБ:** выключить VM, выполнить
> `qemu-img resize build\portable.qcow2 12G`, загрузиться снова — `cloud-initramfs-growroot`
> растянет раздел 2, а `scripts/usb-growfs.service` (`resize2fs /dev/sda2` при загрузке) — файловую систему ext4.
> На реальной флешке >32 ГБ growroot + `usb-growfs.service` затем растянут корень на весь объём.

## 4. Развёртывание `/opt/usb-ai/`

```powershell
# в гостях создать каталоги
ssh -i build\id_ed25519 -p 2222 root@127.0.0.1 "mkdir -p /opt/usb-ai/{bin,models,static} /root/ai-stage"
# исходники модуля
scp -i build\id_ed25519 -P 2222 usb-ai\*.py usb-ai\download_7b.sh usb-ai\tmpfiles-usb-ai.conf root@127.0.0.1:/opt/usb-ai/
scp -i build\id_ed25519 -P 2222 usb-ai\static\index.html root@127.0.0.1:/opt/usb-ai/static/
scp -i build\id_ed25519 -P 2222 usb-ai\bin\usb-ai-root-helper root@127.0.0.1:/opt/usb-ai/bin/
# systemd-юниты, autostart, ярлык
scp -i build\id_ed25519 -P 2222 usb-ai\systemd\*.service usb-ai\autostart\*.desktop usb-ai\desktop\*.desktop usb-ai\tmpfiles-usb-ai.conf root@127.0.0.1:/root/ai-stage/
# модель и архив llama.cpp
scp -i build\id_ed25519 -P 2222 build\ai\qwen2.5-1.5b-instruct-q4_k_m.gguf root@127.0.0.1:/opt/usb-ai/models/
scp -i build\id_ed25519 -P 2222 build\ai\llama-b13385-bin-ubuntu-x64.tar.gz root@127.0.0.1:/root/ai-stage/llama.tar.gz
# распаковать llama.cpp в /opt/usb-ai/bin (tar сохраняет симлинки)
ssh -i build\id_ed25519 -p 2222 root@127.0.0.1 "tar -xzf /root/ai-stage/llama.tar.gz -C /opt/usb-ai/bin --strip-components=1 && rm /root/ai-stage/llama.tar.gz && bash /root/deploy-ai.sh"
```

`deploy-ai.sh` устанавливает `python3-venv python3-pip pciutils x11-xserver-utils power-profiles-daemon curl`,
создаёт `/opt/usb-ai/venv` (`fastapi uvicorn openai psutil requests`), настраивает права, sudoers
только на `usb-ai-root-helper`, tmpfiles `/run/usb-ai`, systemd-сервисы, autostart Агента №2 и ярлык
«ИИ-Помощник» на рабочем столе, проверяет `ldd`/`llama-server --version` и профайлер.

## 5. Тесты в QEMU

Для тестов ИИ используйте **`-cpu max`** (иначе нет AVX2/FMA/F16C и будет `fallback_rules`).
Для автозапуска Агента №2 после входа в сессию на время тестов можно временно включить автовход LightDM:

```bash
cat > /etc/lightdm/lightdm.conf.d/50-autologin.conf <<'EOF'
[Seat:*]
autologin-user=user
autologin-user-timeout=0
EOF
```

Затем перезагрузить VM (запуск QEMU с `-m 2048` / `-m 6144`). Проверки:

```bash
cat /run/ai_mode.json; cat /run/sysadmin_report.json; cat /run/hw_profile.json
xfconf-query -c xfwm4 -p /general/use_compositing   # от имени user в сессии (DISPLAY=:0, XAUTHORITY=...)
curl -s http://127.0.0.1:8501/api/status
curl -s -X POST http://127.0.0.1:8501/api/chat -H 'Content-Type: application/json' -d '{"message":"Привет! Какое у меня железо и какой режим ИИ?"}'
```

Базовые тесты загрузки:
- **legacy BIOS:** QEMU `-machine pc` без `-kernel` (SeaBIOS загружает MBR/GRUB);
- **UEFI:** `-machine q35` + два pflash-диска: `edk2-x86_64-code.fd` (readonly) и копия `edk2-i386-vars.fd`;
- **UEFI + Secure Boot:** вместо кода — `edk2-x86_64-secure-code.fd`; проверить `mokutil --sb-state` (SecureBoot enabled) и загрузку;
- **growroot:** `Copy-Item build\portable.qcow2 build\test-grow.qcow2; & qemu-img resize build\test-grow.qcow2 24G`, загрузиться, `df -h /` и `lsblk` — корень ~23G;
- **сохранение:** создать файл в `/home/user`, перезагрузиться, проверить наличие.

## 6. Финализация и образ

В гостях (root):

```bash
rm -f /etc/lightdm/lightdm.conf.d/50-autologin.conf      # вернуть вход по паролю
rm -f /root/.ssh/authorized_keys /etc/ssh/sshd_config.d/10-root.conf
systemctl restart ssh
apt-get clean; rm -rf /var/lib/apt/lists/* /root/ai-stage /tmp/* /root/network-interfaces.d.bak /root/interfaces.qemu.bak
history -c; sync; poweroff
```

На хосте (QEMU выключен):

```powershell
& "C:\Program Files\qemu\qemu-img.exe" convert -O raw build\portable.qcow2 build\usb-linux.img
# запись на флешку >32 ГБ (от администратора): Rufus в режиме dd / balenaEtcher / Win32DiskImager / dd
# ВНИМАНИЕ: все данные на флешке будут уничтожены. Проверьте букву/модель диска!
```

## Примечания

- `preseed.cfg` содержит публичный SSH-ключ-заглушку — замените на свой `build\id_ed25519.pub`.
- Временные файлы (`build/`, `iso/`, `*.gguf`, `*.img`, `*.qcow2`, `logs/`, ключи) в `.gitignore` и в репозиторий не попадают.
- Все команды соответствуют реальной сборке; полный журнал — в корневом `REPORT.md`.
