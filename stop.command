#!/bin/bash
# Wylacza stream deck dzialajacy w tle (macOS).
cd "$(dirname "$0")" || exit 1
# Deck z autostartu (autostart.command): wylacz do nastepnego logowania, zeby launchd go nie podnosil
launchctl bootout "gui/$(id -u)" "$HOME/Library/LaunchAgents/pl.streamdeck.deck.plist" 2>/dev/null
if pkill -f "$PWD/server.py"; then echo "Wylaczono stream deck."; else echo "Stream deck nie dzialal."; fi
