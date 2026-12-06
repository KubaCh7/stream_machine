#!/bin/bash
# Okno "Deck - ustawienia" (macOS). Zamkniecie okna = koniec programu.
cd "$(dirname "$0")" || exit 1
nohup python3 "$PWD/ustawienia.pyw" >/dev/null 2>&1 &
