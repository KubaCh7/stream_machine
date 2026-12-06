#!/bin/bash
# Wylacza stream deck dzialajacy w tle (macOS).
cd "$(dirname "$0")" || exit 1
if pkill -f "$PWD/server.py"; then echo "Wylaczono stream deck."; else echo "Stream deck nie dzialal."; fi
