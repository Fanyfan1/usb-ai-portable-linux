#!/bin/bash
# Развёртывание мультиагентного модуля /opt/usb-ai в уже установленной системе.
# Запускается от root. Ожидает:
#   /opt/usb-ai/{profiler.py,orchestrator.py,agent_sysadmin.py,agent_assistant.py,download_7b.sh}
#   /opt/usb-ai/static/index.html
#   /opt/usb-ai/bin/{llama-server,lib*.so*,usb-ai-root-helper}
#   /opt/usb-ai/models/qwen2.5-1.5b-instruct-q4_k_m.gguf
#   /root/ai-stage/{usb-ai-orchestrator.service,usb-ai-assistant.service,tmpfiles-usb-ai.conf,usb-ai-sysadmin.desktop,ai-assistant.desktop}
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

echo "===== [1] df before ====="
df -hT /

echo "===== [2] Install runtime packages ====="
apt-get update
apt-get install -y python3-venv python3-pip pciutils x11-xserver-utils power-profiles-daemon curl
apt-get clean
rm -rf /var/lib/apt/lists/*

echo "===== [3] Python venv ====="
python3 -m venv /opt/usb-ai/venv
/opt/usb-ai/venv/bin/pip install --no-cache-dir --disable-pip-version-check \
  fastapi uvicorn openai psutil requests
/opt/usb-ai/venv/bin/python - <<'PY'
import fastapi, uvicorn, openai, psutil, requests
print("venv ok:", "fastapi", fastapi.__version__, "openai", openai.__version__)
PY

echo "===== [4] Permissions on /opt/usb-ai ====="
chown -R root:root /opt/usb-ai
chmod 755 /opt/usb-ai /opt/usb-ai/bin /opt/usb-ai/static
chmod 644 /opt/usb-ai/*.py /opt/usb-ai/static/index.html /opt/usb-ai/models/*.gguf 2>/dev/null || true
chmod 755 /opt/usb-ai/*.py /opt/usb-ai/download_7b.sh /opt/usb-ai/bin/usb-ai-root-helper /opt/usb-ai/bin/llama-server 2>/dev/null || true
chmod -R a+rX /opt/usb-ai
# хелпер и его каталог не должны быть доступны на запись пользователю
chmod 755 /opt/usb-ai/bin /opt/usb-ai/bin/usb-ai-root-helper
chmod 644 /opt/usb-ai/bin/*.so* 2>/dev/null || true

echo "===== [5] Sudoers: только узкий root-хелпер ====="
cat > /etc/sudoers.d/usb-ai <<'EOF'
user ALL=(root) NOPASSWD: /opt/usb-ai/bin/usb-ai-root-helper
EOF
chmod 440 /etc/sudoers.d/usb-ai
visudo -cf /etc/sudoers.d/usb-ai

echo "===== [6] tmpfiles + systemd units ====="
cp -f /root/ai-stage/tmpfiles-usb-ai.conf /etc/tmpfiles.d/usb-ai.conf
systemd-tmpfiles --create /etc/tmpfiles.d/usb-ai.conf
cp -f /root/ai-stage/usb-ai-orchestrator.service /etc/systemd/system/usb-ai-orchestrator.service
cp -f /root/ai-stage/usb-ai-assistant.service /etc/systemd/system/usb-ai-assistant.service
chmod 644 /etc/systemd/system/usb-ai-orchestrator.service /etc/systemd/system/usb-ai-assistant.service
systemctl daemon-reload
systemctl enable usb-ai-orchestrator.service usb-ai-assistant.service

echo "===== [7] Autostart Агента №2 и ярлык на рабочем столе ====="
mkdir -p /home/user/.config/autostart /home/user/Desktop
install -o user -g user -m 644 /root/ai-stage/usb-ai-sysadmin.desktop /home/user/.config/autostart/usb-ai-sysadmin.desktop
install -o user -g user -m 755 /root/ai-stage/ai-assistant.desktop /home/user/Desktop/ai-assistant.desktop
if [ -d "/home/user/Рабочий стол" ]; then
  install -o user -g user -m 755 /root/ai-stage/ai-assistant.desktop "/home/user/Рабочий стол/ai-assistant.desktop"
fi
# Отключаем автоблокировку экрана light-locker (удобно для демонстраций/конкурса)
if [ -f /etc/xdg/autostart/light-locker.desktop ]; then
  install -o user -g user -m 644 /etc/xdg/autostart/light-locker.desktop /home/user/.config/autostart/light-locker.desktop
  grep -q '^Hidden=' /home/user/.config/autostart/light-locker.desktop \
    && sed -i 's/^Hidden=.*/Hidden=true/' /home/user/.config/autostart/light-locker.desktop \
    || echo 'Hidden=true' >> /home/user/.config/autostart/light-locker.desktop
  grep -q '^X-GNOME-Autostart-enabled=' /home/user/.config/autostart/light-locker.desktop \
    && sed -i 's/^X-GNOME-Autostart-enabled=.*/X-GNOME-Autostart-enabled=false/' /home/user/.config/autostart/light-locker.desktop \
    || echo 'X-GNOME-Autostart-enabled=false' >> /home/user/.config/autostart/light-locker.desktop
fi
chown -R user:user /home/user/.config /home/user/Desktop
# Помечаем ярлык как доверенный для xfdesktop (если доступен gio/dbus)
su - user -c "dbus-run-session -- gio set /home/user/Desktop/ai-assistant.desktop metadata::trusted true" 2>/dev/null || \
  su - user -c "gio set /home/user/Desktop/ai-assistant.desktop metadata::trusted true" 2>/dev/null || true
# на всякий случай: xfce4-terminal? не нужен; убеждаемся, что /home/user/Desktop существует в xdg-user-dirs
cat /home/user/.config/user-dirs.dirs 2>/dev/null || true

echo "===== [8] Проверка llama-server и библиотек ====="
LD_LIBRARY_PATH=/opt/usb-ai/bin ldd /opt/usb-ai/bin/llama-server | grep -i 'not found' && echo "WARN: missing libs" || echo "all libs resolved (LD_LIBRARY_PATH=/opt/usb-ai/bin)"
LD_LIBRARY_PATH=/opt/usb-ai/bin /opt/usb-ai/bin/llama-server --version 2>&1 | head -n 5 || true

echo "===== [9] Smoke test профайлера ====="
/opt/usb-ai/venv/bin/python /opt/usb-ai/profiler.py --output /tmp/hw_profile_test.json && rm -f /tmp/hw_profile_test.json

echo "===== [10] Итог ====="
ls -la /opt/usb-ai /opt/usb-ai/bin | head -n 40
du -sh /opt/usb-ai/* 2>/dev/null
df -hT /
echo "=== DEPLOY AI DONE ==="
