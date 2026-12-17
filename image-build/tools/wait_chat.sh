#!/bin/bash
# Ждёт завершения /api/chat в госте (для тестов в QEMU TCG) и печатает тайминги LLM.
# После перезапуска usb-ai-assistant его процесс в journal — python[3464].
for i in $(seq 1 150); do
  if journalctl -b -u usb-ai-assistant --no-pager | grep 'POST /api/chat' | grep -q 'python\[3464\]'; then break; fi
  sleep 20
done
date +%T
echo ===LLAMA
tail -n 22 /run/usb-ai/llama-server.log | cut -c1-200
echo ===JOURNAL
journalctl -b -u usb-ai-assistant --no-pager | grep 'POST /api/chat' | tail -n 3
