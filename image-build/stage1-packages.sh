#!/bin/bash
# Stage 1: install software + basic configuration inside the installed system
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

echo "=== [1] System info before changes ==="
lsblk -o NAME,SIZE,TYPE,FSTYPE,LABEL,MOUNTPOINT
echo "--- sfdisk"; sfdisk -l /dev/sda
echo "--- df"; df -hT
echo "--- boot/efi"; ls -la /boot/efi 2>/dev/null || true

echo "=== [1b] Hostname portable ==="
hostnamectl set-hostname portable || true
sed -i -E 's/\bdebian\b/portable/g' /etc/hosts || true
echo "--- hostname: \LenovoLegion7"; cat /etc/hosts

echo "=== [2] Clean apt sources (drop cdrom and deb-src entries) ==="
sed -i -E '/^deb cdrom:/d; /^deb-src /d' /etc/apt/sources.list 2>/dev/null || true
ls -la /etc/apt/sources.list.d/ || true
cat /etc/apt/sources.list 2>/dev/null || true
for f in /etc/apt/sources.list.d/*.sources; do [ -f "$f" ] && { echo "--- $f"; cat "$f"; }; done

echo "=== [3] apt update ==="
apt-get update

echo "=== [4] Install packages ==="
WANTED="task-xfce-desktop lightdm lightdm-gtk-greeter libreoffice libreoffice-gtk3 libreoffice-l10n-ru libreoffice-help-ru hunspell-ru hyphen-ru mythes-ru \
firefox-esr firefox-esr-l10n-ru \
firmware-linux firmware-iwlwifi firmware-realtek firmware-atheros firmware-brcm80211 firmware-misc-nonfree firmware-sof-signed \
firmware-amd-graphics firmware-intel-graphics firmware-intel-misc firmware-mediatek intel-microcode amd64-microcode \
network-manager-gnome modemmanager mobile-broadband-provider-info usb-modeswitch gnome-keyring libpam-gnome-keyring \
openvpn network-manager-openvpn network-manager-openvpn-gnome openconnect network-manager-openconnect network-manager-openconnect-gnome \
network-manager-l2tp network-manager-l2tp-gnome network-manager-strongswan network-manager-fortisslvpn network-manager-fortisslvpn-gnome \
network-manager-ssh network-manager-ssh-gnome wireguard wireguard-tools libstrongswan-extra-plugins libcharon-extra-plugins \
gvfs-backends gvfs-fuse thunar-archive-plugin file-roller p7zip-full unzip zip xarchiver \
xfce4-whiskermenu-plugin xfce4-taskmanager xfce4-clipman-plugin xfce4-notifyd xfce4-pulseaudio-plugin xfce4-screenshooter xfce4-terminal mousepad ristretto \
gparted dosfstools mtools fonts-noto-core fonts-noto-color-emoji fonts-liberation fonts-dejavu-core \
mokutil efibootmgr grub-pc-bin"
OK=""
SKIP=""
for p in $WANTED; do
  if apt-cache show "$p" >/dev/null 2>&1 && ! apt-cache policy "$p" 2>/dev/null | grep -q 'Candidate: (none)'; then OK="$OK $p"; else SKIP="$SKIP $p"; fi
done
echo "Will install:$OK"
echo "Not found in repo (skipped):$SKIP"
apt-get install -y $OK
apt-get clean

echo "=== [4b] Ensure LightDM + XFCE is the default session ==="
if dpkg -s gdm3 >/dev/null 2>&1; then DEBIAN_FRONTEND=noninteractive apt-get purge -y gdm3 || true; fi
rm -f /etc/systemd/system/display-manager.service
echo /usr/sbin/lightdm > /etc/X11/default-display-manager
systemctl enable lightdm
mkdir -p /etc/lightdm/lightdm.conf.d
printf '[Seat:*]\nuser-session=xfce\n' > /etc/lightdm/lightdm.conf.d/40-portable-session.conf

echo "=== [5] Locale + keyboard ==="
grep -q '^ru_RU.UTF-8 UTF-8' /etc/locale.gen || echo 'ru_RU.UTF-8 UTF-8' >> /etc/locale.gen
grep -q '^en_US.UTF-8 UTF-8' /etc/locale.gen || echo 'en_US.UTF-8 UTF-8' >> /etc/locale.gen
locale-gen
cat > /etc/default/locale <<'EOF'
LANG=ru_RU.UTF-8
LANGUAGE=ru:en
LC_NUMERIC=ru_RU.UTF-8
LC_TIME=ru_RU.UTF-8
LC_MONETARY=ru_RU.UTF-8
LC_PAPER=ru_RU.UTF-8
LC_NAME=ru_RU.UTF-8
LC_ADDRESS=ru_RU.UTF-8
LC_TELEPHONE=ru_RU.UTF-8
LC_MEASUREMENT=ru_RU.UTF-8
LC_IDENTIFICATION=ru_RU.UTF-8
EOF
cat > /etc/default/keyboard <<'EOF'
XKBMODEL="pc105"
XKBLAYOUT="us,ru"
XKBVARIANT=","
XKBOPTIONS="grp:alt_shift_toggle"
BACKSPACE="guess"
EOF
setupcon --force 2>/dev/null || true

echo "=== [6] NO autologin (gnome-keyring must be unlocked by PAM at login) ==="
rm -f /etc/lightdm/lightdm.conf.d/50-autologin.conf
# verify PAM gnome-keyring is active
grep -R "pam_gnome_keyring" /etc/pam.d/ || echo "WARN: pam_gnome_keyring not found in /etc/pam.d"

echo "=== [7] fstab: UUIDs, noatime+commit=60 for ext4 root, /tmp tmpfs ==="
echo "--- before"; cat /etc/fstab
# add noatime,commit=60 to ext4 root mount options, preserving UUID=
sed -i -E 's|^(UUID=[^[:space:]]+[[:space:]]+/[[:space:]]+ext4[[:space:]]+)[^[:space:]]+|\1defaults,noatime,commit=60|' /etc/fstab
# add noatime to vfat ESP if not present
sed -i -E 's|^(UUID=[^[:space:]]+-[^[:space:]]+[[:space:]]+/boot/efi[[:space:]]+vfat[[:space:]]+)([^[:space:]]+)|\1\2,noatime|' /etc/fstab
# drop leftover cdrom entry from installer
sed -i -E '/\/media\/cdrom0/d; /dev\/sr0/d' /etc/fstab
grep -q '[[:space:]]/tmp[[:space:]]' /etc/fstab || printf 'tmpfs\t/tmp\ttmpfs\tdefaults,noatime,mode=1777,size=1G\t0\t0\n' >> /etc/fstab
echo "--- after"; cat /etc/fstab
mount -o remount,noatime,commit=60 / || true
systemctl daemon-reload || true

echo "=== [8] journald volatile (save flash writes) ==="
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/50-portable.conf <<'EOF'
[Journal]
Storage=volatile
RuntimeMaxUse=100M
EOF
systemctl restart systemd-journald || true

echo "=== [9] zram swap config ==="
if [ -f /etc/default/zramswap ]; then
  sed -i -E 's|^#?ALGO=.*|ALGO=lz4|; s|^#?PERCENT=.*|PERCENT=25|; s|^#?PRIORITY=.*|PRIORITY=100|' /etc/default/zramswap
  echo "--- /etc/default/zramswap"; cat /etc/default/zramswap
fi
systemctl enable zramswap.service 2>/dev/null || systemctl enable zramswap 2>/dev/null || echo "WARN: zram service not found"
systemctl list-unit-files | grep -i zram || true

echo "=== [10] Network cleanup: ifupdown only lo, NetworkManager manages everything ==="
ls -la /etc/network/ /etc/network/interfaces.d/ 2>/dev/null || true
cat /etc/network/interfaces 2>/dev/null || true
cp -a /etc/network/interfaces /root/interfaces.qemu.bak 2>/dev/null || true
cat > /etc/network/interfaces <<'EOF'
# This file describes the network interfaces available on your system
# and how to activate them. For more information, see interfaces(5).
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback
EOF
# move any leftover interface stanzas away
if [ -d /etc/network/interfaces.d ]; then mkdir -p /root/network-interfaces.d.bak; mv /etc/network/interfaces.d/* /root/network-interfaces.d.bak/ 2>/dev/null || true; fi
mkdir -p /etc/NetworkManager/conf.d
cat > /etc/NetworkManager/conf.d/10-portable.conf <<'EOF'
[ifupdown]
managed=true
EOF
systemctl disable networking.service 2>/dev/null || true
systemctl enable NetworkManager.service 2>/dev/null || true
echo "--- NM config:"; cat /etc/NetworkManager/NetworkManager.conf 2>/dev/null || true
ls -la /etc/resolv.conf; cat /etc/resolv.conf

echo "=== [11] Growroot initramfs check ==="
dpkg -l cloud-initramfs-growroot | tail -n 1 || true
lsinitramfs /boot/initrd.img-$(uname -r) | grep -i grow || echo "growroot not found in initrd!"

echo "=== [11b] Auto-resize root filesystem after growpart ==="
cat > /etc/systemd/system/usb-growfs.service <<'EOF'
[Unit]
Description=Expand root ext4 filesystem to fill partition (USB-AI OS)
After=local-fs.target
Before=usb-ai-orchestrator.service graphical.target
ConditionPathExists=/usr/sbin/resize2fs

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'dev=$(findmnt -n -o SOURCE /); [ -n "$dev" ] && resize2fs "$dev" >/dev/null 2>&1 || true'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable usb-growfs.service

echo "=== [12] Update initramfs + grub ==="
update-initramfs -u -k all
update-grub

echo "=== [13] GRUB package state (biarch check) ==="
dpkg -l 'grub*' 'shim*' | grep '^ii' || true
apt-cache show grub-efi-amd64-signed | grep -E '^(Package|Depends|Conflicts|Breaks|Replaces):' || true
apt-cache show grub-efi-amd64 | grep -E '^(Package|Depends|Conflicts|Breaks|Replaces):' || true
apt-cache show grub-pc | grep -E '^(Package|Depends|Conflicts|Breaks|Replaces):' || true

echo "=== DONE stage1 ==="
