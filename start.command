#!/bin/bash
# Odpala stream deck w tle (macOS). Wylaczenie: stop.command
cd "$(dirname "$0")" || exit 1
if pgrep -f "$PWD/server.py" >/dev/null; then
  echo "Stream deck juz dziala."
else
  nohup python3 "$PWD/server.py" >> deck.log 2>&1 &
  echo "Stream deck dziala. Na telefonie otworz: http://localhost:8080"
fi
echo "To okno mozesz zamknac."
