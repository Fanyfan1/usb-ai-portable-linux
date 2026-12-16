#!/bin/bash
# Stage 2: dual bootloader (BIOS MBR + UEFI Secure Boot removable) and verification
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
LOG=/root/stage2.log
exec > >(tee -a "$LOG") 2>&1

echo "===== [1] GRUB/Shim package state BEFORE ====="
dpkg -l 'grub*' 'shim*' 2>/dev/null | grep -E '^(ii|un)' || true
for p in grub-pc grub-pc-bin grub-efi-amd64 grub-efi-amd64-bin grub-efi-amd64-signed shim-signed; do
  echo "--- $p"; apt-cache show "$p" 2>/dev/null | grep -E '^(Package|Version|Depends|Conflicts|Breaks|Replaces|Provides):' | head -n 12 || true
done

echo "===== [2] Simulate EFI packages install ====="
apt-get -s install grub-efi-amd64-signed shim-signed sbsigntool 2>&1 | tail -n 25

echo "===== [3] Ensure BIOS GRUB in MBR (before touching EFI pkgs) ====="
grub-install --target=i386-pc --reinstall /dev/sda 2>&1
echo "bios grub rc=$?"

echo "===== [4] Install EFI signed GRUB + shim ====="
apt-get install -y grub-efi-amd64-signed shim-signed sbsigntool 2>&1 | tail -n 30
echo "apt rc=$?"
echo "--- package state AFTER:"
dpkg -l 'grub*' 'shim*' 2>/dev/null | grep -E '^ii' || true

echo "===== [5] Check grub-pc-bin still present; fallback? ====="
dpkg -l grub-pc-bin | grep '^ii' || echo "WARN: grub-pc-bin missing"
ls /usr/lib/grub/i386-pc/ | head -n 3
ls /usr/lib/grub/x86_64-efi/ | head -n 3

echo "===== [6] Partition table before ESP fix ====="
sfdisk -l /dev/sda
sfdisk -d /dev/sda

echo "===== [7] Ensure partition 1 is ESP (type ef) and bootable ====="
# type ef for ESP; keep boot flag
sfdisk --part-type /dev/sda 1 ef 2>&1 || echo "sfdisk --part-type rc=$?"
# make sure bootable flag is set (idempotent)
echo "bootable" > /dev/null
sfdisk -A /dev/sda 1 2>&1 || true
echo "--- partition table after ESP fix:"
sfdisk -l /dev/sda
sfdisk -d /dev/sda

echo "===== [8] UEFI GRUB install (debian id + removable fallback) ====="
mkdir -p /boot/efi/EFI/debian /boot/efi/EFI/BOOT
grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=debian --uefi-secure-boot --no-nvram --recheck 2>&1
echo "grub-install debian rc=$?"
grub-install --target=x86_64-efi --efi-directory=/boot/efi --removable --uefi-secure-boot --no-nvram --recheck 2>&1
echo "grub-install removable rc=$?"

echo "===== [9] Inspect ESP and identify binaries ====="
find /boot/efi -type f | sort | while read -r f; do printf '%s  ' "$(sha256sum "$f" | cut -d' ' -f1)"; ls -l "$f" | awk '{print $5, $9}'; done
echo "--- shim/grub signed files from packages:"
dpkg -L shim-signed 2>/dev/null | grep -Ei '\.(efi|signed)$' || true
dpkg -L grub-efi-amd64-signed 2>/dev/null | grep -Ei '\.(efi|signed)$' || true
SHIM=$(dpkg -L shim-signed 2>/dev/null | grep -E 'shimx64\.efi(\.signed)?$' | head -n 1)
GRUBEFI=$(dpkg -L grub-efi-amd64-signed 2>/dev/null | grep -E 'grubx64\.efi(\.signed)?$' | head -n 1)
echo "SHIM=$SHIM"; echo "GRUBEFI=$GRUBEFI"
[ -n "$SHIM" ] && sha256sum "$SHIM"
[ -n "$GRUBEFI" ] && sha256sum "$GRUBEFI"

echo "===== [10] Guarantee BOOTX64.EFI is signed shim (not grubx64) ====="
if [ -n "$SHIM" ] && [ -n "$GRUBEFI" ]; then
  if ! cmp -s "$SHIM" /boot/efi/EFI/BOOT/BOOTX64.EFI; then
    echo "BOOTX64.EFI is not shim -> fixing manually from signed packages"
    cp -f "$SHIM" /boot/efi/EFI/BOOT/BOOTX64.EFI
    cp -f "$GRUBEFI" /boot/efi/EFI/BOOT/grubx64.efi
    MOK=$(dpkg -L shim-signed 2>/dev/null | grep -E 'mmx64\.efi(\.signed)?$' | head -n 1)
    [ -n "$MOK" ] && cp -f "$MOK" /boot/efi/EFI/BOOT/mmx64.efi
    # fallback config next to grubx64 for removable path
    if [ -f /boot/efi/EFI/debian/grub.cfg ]; then cp -f /boot/efi/EFI/debian/grub.cfg /boot/efi/EFI/BOOT/grub.cfg; fi
  fi
fi
echo "--- final ESP tree:"
find /boot/efi -type f -printf '%p  %s bytes\n' | sort
echo "--- compare BOOTX64.EFI with shim:"
[ -n "$SHIM" ] && cmp "$SHIM" /boot/efi/EFI/BOOT/BOOTX64.EFI && echo "OK: EFI/BOOT/BOOTX64.EFI == signed shim" || echo "FAIL: BOOTX64.EFI mismatch"
echo "--- fatal: BOOTX64.EFI == grubx64?"
[ -n "$GRUBEFI" ] && cmp -s "$GRUBEFI" /boot/efi/EFI/BOOT/BOOTX64.EFI && echo "FAIL: BOOTX64.EFI is grubx64!" || echo "OK: BOOTX64.EFI is NOT grubx64"

echo "===== [11] grub.cfg contents ====="
for f in /boot/efi/EFI/debian/grub.cfg /boot/efi/EFI/BOOT/grub.cfg; do [ -f "$f" ] && { echo "--- $f"; cat "$f"; }; done
echo "--- /boot/grub/grub.cfg head"; head -n 30 /boot/grub/grub.cfg

echo "===== [12] Re-run update-grub and BIOS grub-install once more ====="
update-grub 2>&1 | tail -n 10
grub-install --target=i386-pc --reinstall /dev/sda 2>&1 | tail -n 5
echo "bios grub rc=$?"
# verify core.img signature in MBR gap (GRUB)
dd if=/dev/sda bs=512 skip=1 count=16 status=none | strings | grep -m3 -i grub || echo "WARN: no GRUB strings in MBR gap"

echo "===== [13] fstab / network / system state summary ====="
echo "--- fstab"; cat /etc/fstab
echo "--- interfaces"; cat /etc/network/interfaces; ls -la /etc/network/interfaces.d/
echo "--- NM"; cat /etc/NetworkManager/NetworkManager.conf; ls /etc/NetworkManager/conf.d/; cat /etc/NetworkManager/conf.d/*.conf 2>/dev/null
echo "--- resolv.conf"; ls -la /etc/resolv.conf; cat /etc/resolv.conf
echo "--- journald"; cat /etc/systemd/journald.conf.d/*.conf 2>/dev/null
echo "--- zram"; cat /etc/default/zramswap 2>/dev/null; systemctl status zramswap.service --no-pager -l 2>&1 | head -n 8 || true
echo "--- keyring PAM"; grep -R pam_gnome_keyring /etc/pam.d/ || true
echo "--- keyboard"; cat /etc/default/keyboard
echo "--- locale"; cat /etc/default/locale
echo "===== DONE stage2 ====="
