#!/bin/bash
# Deck startuje sam po zalogowaniu na Macu (i wstaje sam, gdyby padl). Wylaczenie autostartu: autostart.command --off
cd "$(dirname "$0")" || exit 1
PLIST="$HOME/Library/LaunchAgents/pl.streamdeck.deck.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null
if [ "$1" = "--off" ]; then
  rm -f "$PLIST"; echo "Autostart wylaczony."; exit 0
fi
PY="$(command -v python3)"
[ -z "$PY" ] && { echo "Brak python3. Najpierw: xcode-select --install"; exit 1; }
pkill -f "$PWD/server.py" 2>/dev/null
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>pl.streamdeck.deck</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$PWD/server.py</string></array>
  <key>WorkingDirectory</key><string>$PWD</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>AbandonProcessGroup</key><true/>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>StandardOutPath</key><string>$PWD/deck.log</string>
  <key>StandardErrorPath</key><string>$PWD/deck.log</string>
</dict></plist>
PL
launchctl bootstrap "gui/$(id -u)" "$PLIST" && echo "Gotowe: deck dziala i bedzie startowal sam po wlaczeniu Maca."
