#!/bin/bash
# Загрузка тяжёлой модели Qwen2.5-7B-Instruct (Q4_K_M, ~4.5 ГБ) на реальной флешке
# после первого старта, когда корневой раздел растянулся на весь объём (>32 ГБ).
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
MODELS="$DIR/models"
URL="https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf"
FILE="$MODELS/qwen2.5-7b-instruct-q4_k_m.gguf"
MIN_BYTES=4400000000
NEED_MB=4800

mkdir -p "$MODELS"

FREE_MB="$(df -Pm "$MODELS" | awk 'NR==2 {print $4}')"
echo "Свободно в $MODELS: ${FREE_MB} МБ (нужно ~${NEED_MB} МБ)"
if [ "${FREE_MB:-0}" -lt "$NEED_MB" ]; then
  echo "ОШИБКА: недостаточно свободного места для 7B (~4.5 ГБ)." >&2
  echo "Проверьте, что флешка >32 ГБ и корневой раздел растянут: df -h / ; lsblk" >&2
  echo "При необходимости расширьте раздел вручную (gparted) и повторите запуск." >&2
  exit 1
fi

if [ -f "$FILE" ] && [ "$(stat -c%s "$FILE")" -ge "$MIN_BYTES" ]; then
  echo "Модель уже скачана: $FILE"
else
  echo "Скачивание Qwen2.5-7B-Instruct Q4_K_M (~4.5 ГБ) с поддержкой докачки..."
  curl -L --fail --retry 5 -C - -o "$FILE" "$URL"
  SIZE="$(stat -c%s "$FILE")"
  if [ "$SIZE" -lt "$MIN_BYTES" ]; then
    echo "ОШИБКА: файл меньше ожидаемого ($SIZE байт). Удалите его и повторите." >&2
    exit 1
  fi
fi

echo "Готово: $FILE ($(du -h "$FILE" | cut -f1))"
echo "Перезапускаю оркестратор, чтобы он выбрал 7B (нужно >= 8192 МБ ОЗУ)..."
if [ "$(id -u)" -eq 0 ]; then
  "$DIR/bin/usb-ai-root-helper" restart-orchestrator
else
  sudo -n "$DIR/bin/usb-ai-root-helper" restart-orchestrator
fi
echo "Проверьте: cat /run/ai_mode.json"
