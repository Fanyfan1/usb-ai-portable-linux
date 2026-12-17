#!/bin/bash
# Финальная очистка образа перед записью на флешку. Запускать по SSH как root.
set -u
echo "=== [1] purge test packages (ovmf) + autoremove + apt clean"
DEBIAN_FRONTEND=noninteractive apt-get purge -y ovmf >/dev/null 2>&1 || true
DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y >/dev/null 2>&1 || true
apt-get clean
rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*.deb /tmp/* /var/tmp/* 2>/dev/null || true

echo "=== [2] installed kernels"
dpkg -l 'linux-image*' 2>/dev/null | awk '/^ii/{print $2, $3}'

echo "=== [3] remove autologin, keep portable session config"
rm -f /etc/lightdm/lightdm.conf.d/50-autologin.conf
ls -la /etc/lightdm/lightdm.conf.d/
cat /etc/lightdm/lightdm.conf.d/40-portable-session.conf

echo "=== [4] clean root test files"
rm -rf /root/ai-stage /root/stage1* /root/stage2* /root/deploy-ai* /root/*.py /root/*.sh /root/*.log \
       /root/lltest* /root/check_wanted.sh /root/persist-test.txt \
       /root/.cache /root/.bash_history /root/.python_history /root/.wget-hsts 2>/dev/null || true
rm -f /home/user/persist-test.txt /home/user/.bash_history /home/user/.python_history 2>/dev/null || true
ls -la /root/

echo "=== [5] verify AI files, desktop shortcut, light-locker off"
ls -la /home/user/Desktop/ /home/user/.config/autostart/ 2>/dev/null
grep -E '^(Hidden|X-GNOME-Autostart-enabled)=' /home/user/.config/autostart/light-locker.desktop 2>/dev/null
test -f /opt/usb-ai/agent_sysadmin.py && test -f /opt/usb-ai/agent_assistant.py && test -x /opt/usb-ai/bin/llama-server && echo AI_FILES_OK
du -sh /opt/usb-ai 2>/dev/null

echo "=== [6] ssh: disable root login and remove key LAST"
rm -f /etc/ssh/sshd_config.d/10-root.conf
grep -RhnE '^(PermitRootLogin|PasswordAuthentication)' /etc/ssh/sshd_config /etc/ssh/sshd_config.d/ 2>/dev/null | head -n 10
rm -f /root/.ssh/authorized_keys
systemctl restart ssh
systemctl is-active ssh usb-ai-orchestrator usb-ai-assistant
echo "failed units:"; systemctl --failed --no-legend

echo "=== [7] df/free, sync, poweroff"
df -hT / /boot/efi | sed -n '1,4p'
free -m | sed -n '2p'
sync; sync
echo FINALIZE_DONE
poweroff
