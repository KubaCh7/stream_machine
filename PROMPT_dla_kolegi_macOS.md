# Stream deck z telefonu (Android + macOS) – zbuduj od zera

Zbuduj mi „stream deck”: telefon z Androidem podłączony kablem USB do Maca pokazuje ładne przyciski, a Mac wykonuje akcje (multimedia, głośność, skróty, otwieranie aplikacji i stron, zamykanie aplikacji). Komunikacja tylko po kablu przez `adb reverse` – serwer słucha wyłącznie na 127.0.0.1.

Zasady: odpowiadaj po polsku, krótko; nic z gitem bez prośby; przed instalowaniem czegokolwiek lub kasowaniem danych powiedz co i czekaj na OK; kroki, które muszę zrobić sam (zgody w Ustawieniach systemowych, „Zezwól na debugowanie USB” na telefonie), opisz dokładnie. Testuj na prawdziwym telefonie.

## 0. Sprawdź środowisko
- macOS, Python 3 (`python3 --version`; serwer tylko na bibliotece standardowej), ADB (`adb version`; jeśli brak – zaproponuj `brew install android-platform-tools`), `adb devices` (ma być `device`).
- Telefon: `adb shell getprop ro.product.model`, `adb shell wm size`, `adb shell wm density`, wersja Chrome: `adb shell dumpsys package com.android.chrome | grep versionName`. Jeśli Chrome < 105 – bez container queries i `color-mix()`, rozmiary licz w JS.
- Aplikacje: `ls /Applications`. Jeśli telefon to iPhone, a nie Android – zatrzymaj się i powiedz mi (wtedy potrzebna jest wersja po Wi-Fi z tokenem).

## 1. Pliki (`~/Desktop/streamdeck`)
`server.py`, `config.json`, `start.command`, `stop.command`, `web/index.html`, `web/manifest.json`, `web/sw.js`, `web/icons/`, `web/fonts/`, `web/favicons/`.

## 2. Serwer `server.py` (stdlib)
- `ThreadingHTTPServer` na `127.0.0.1:8080`, `allow_reuse_address = False`; wątek co 5 s: `adb reverse tcp:8080 tcp:8080` (pełna ścieżka do adb – launchd nie ma PATH z Homebrew).
- `config.json` czytany przy każdym żądaniu; zapis atomowy (`os.replace`) pod blokadą.
- Endpointy: `GET /` + pliki z `web/` (`/icons/<n>.png`, `/fonts/<n>.woff2`, `/favicons/<n>.<png|ico|svg|jpg|webp|gif>` – nazwy tylko alfanumeryczne, favicony z `Content-Security-Policy: default-src 'none'`); `GET /config` (publiczne pola przycisków), `GET /version` (mtime plików web i configu), `GET /state`; `POST /press/<i>` → `{ok, state}`, `POST /hold/<i>` (zamknij wszystkie), `POST /button/<i>` (edycja własnego przycisku `{url,label,private}` / `{clear:true}`, tylko akcje url/empty, max 4 KB), `POST /state/<mic|deaf>/toggle`.
- Akcje na macOS (wszystko przez `subprocess.run([...])` z listą argumentów, bez `shell=True`):
  - Multimedia (play/pauza, następny, poprzedni): klawisze multimedialne przez `osascript -l JavaScript` z mostkiem ObjC (`NSEvent.otherEventWithType...` subtype 8, data1 = (kod << 16) | (0xA << 8) / (0xB << 8), potem `CGEventPost`) – kody: play 16, next 17, prev 18. Jeśli to się nie uda – zapytaj, czy możesz doinstalować `pyobjc-framework-Quartz`.
  - Głośność: `osascript -e 'set volume output volume ((output volume of (get volume settings)) ± 6)'`; wyciszenie: przełącz `output muted`. Stan „Wycisz” czytaj NAPRAWDĘ: `osascript -e 'output muted of (get volume settings)'`.
  - Klawisze/skróty: `osascript -e 'tell application "System Events" to key code N using {...}'` (Page Up = 116, Page Down = 121). „Pulpit” = pokaż biurko (sprawdź, co działa u mnie: F11 = key code 103 albo Cmd+F3 = key code 99 using command down).
  - `open`: `open -a "<Aplikacja>"`; `target` może być listą (kilka aplikacji naraz).
  - `url`: Brave w oknie prywatnym: `open -na "Brave Browser" --args --incognito <url>` (jeśli brak Brave – `open <url>`). Walidacja adresu: dopisz `https://` gdy brak schematu, tylko http/https, host tylko `[a-z0-9.-]` lub IPv6 w nawiasach, port musi być liczbą (`javascript:alert(1)` odrzucone), bez spacji i cudzysłowów.
  - `empty`: puste miejsce.
  - `endtask`: stuknięcie = ŁAGODNIE zamknij aplikację na wierzchu (`System Events` → `name of first process whose frontmost is true` → `tell application id <bundle id> to quit`, czyli jak Cmd+Q – może zapytać o zapis). Przytrzymanie 5 s = to samo dla wszystkich procesów z `background only is false`. Chronione (nigdy nie zamykać): Finder, Dock, SystemUIServer, ControlCenter, NotificationCenter, loginwindow, WindowServer, python/python3 (ten serwer), plus lista `zostaw` z configu.
- Stany: `mic`/`deaf` pamiętane na serwerze po kliknięciach (Discord nie daje odczytu; deafen wycisza też mikrofon, mikrofon w czasie deafenu zdejmuje oba), `pcmute` = prawdziwy stan z macOS.
- Ikony stron: po zapisie adresu w tle pobierz ikonę Z TEJ STRONY (bez usług typu Google): `apple-touch-icon` → SVG → `rel=icon` (największy `sizes`) → `/favicon.ico`; limity 400 KB / 300 KB, timeout 6 s; zapis `web/favicons/<sha1(host)[:12]>.<ext>`, w configu `icon: "fav:<plik>"`.
- Uprawnienia macOS: wysyłanie klawiszy i sterowanie System Events wymaga zgody w Ustawienia systemowe → Prywatność i ochrona → Dostępność (oraz Automatyzacja) dla programu, który uruchamia serwer (python3 / osascript). Powiedz mi dokładnie, co mam zaznaczyć.

## 3. `config.json`
```json
{
  "port": 8080, "columns_landscape": 7, "columns_portrait": 3, "zostaw": [],
  "buttons": [
    {"group": "media", "label": "Poprzedni", "icon": "prev", "action": "media", "key": "prev"},
    {"group": "media", "label": "Play / Pauza", "icon": "play_pause", "action": "media", "key": "play_pause"},
    {"group": "media", "label": "Następny", "icon": "next", "action": "media", "key": "next"},
    {"group": "media", "label": "Ciszej", "icon": "vol_down", "action": "volume", "step": -6},
    {"group": "media", "label": "Głośniej", "icon": "vol_up", "action": "volume", "step": 6},
    {"group": "media", "label": "Wycisz", "icon": "mute", "action": "mute", "state": "pcmute"},
    {"group": "akcje", "label": "Mikrofon", "icon": "mic", "action": "key", "keys": ["pageup"], "state": "mic"},
    {"group": "akcje", "label": "Deafen", "icon": "headphones", "action": "key", "keys": ["pagedown"], "state": "deaf"},
    {"group": "akcje", "label": "Pulpit", "icon": "desktop", "action": "key", "keys": ["f11"]},
    {"group": "akcje", "label": "Zakończ", "icon": "endtask", "action": "endtask", "double": true},
    {"group": "wlasne", "label": "Strona", "icon": "globe", "action": "url", "url": "", "private": true},
    {"group": "wlasne", "label": "Pusty", "icon": "plus", "action": "empty"},
    {"group": "wlasne", "label": "Pusty", "icon": "plus", "action": "empty"},
    {"group": "apki", "label": "Spotify", "icon": "app:spotify", "action": "open", "target": "Spotify"}
  ]
}
```
Grupę „apki” wypełnij aplikacjami, które naprawdę mam (zapytaj które). Mikrofon/Deafen = Page Up/Down: powiedz mi, żebym raz przypisał je w Discordzie (Ustawienia → Skróty klawiszowe; Discord może poprosić o zgodę na monitorowanie wejścia).
Ikony aplikacji: z paczek `.app` – nazwa ikony z `Contents/Info.plist` (`CFBundleIconFile`, `plistlib`), konwersja `sips -s format png -Z 256 <plik.icns> --out web/icons/<nazwa>.png`. Obejrzyj wynik przed pójściem dalej.

## 4. Wygląd (`web/index.html`, jeden plik, czysty HTML/CSS/JS)
- Czcionka **Manrope** (OFL): woff2 latin + latin-ext z Fontsource (`cdn.jsdelivr.net/fontsource/fonts/manrope:vf`) do `web/fonts`, `@font-face` z `unicode-range` (polskie znaki), `preload`.
- Ikony akcji: **Phosphor Icons duotone** (MIT, `@phosphor-icons/core@2/assets/duotone/*.svg` z jsdelivr) jako inline SVG z `fill="currentColor"`: skip-back, play-pause, skip-forward, speaker-low, speaker-high, speaker-slash, microphone, headphones, monitor, x-circle, globe, plus-circle, sun, moon. Licencje do `web/fonts/LICENCJE.txt`.
- Styl bez koloru w ramie, bez gradientów, poświat i cieni. Jasny: tło #f2f4f7, panele białe z ramką 1 px #e6e6e6, klawisze #f2f4f7, tekst #0a0a0a. Ciemny: tło #0b0c0e, panele #141518, klawisze #1e2024, tekst #f2f3f5. Zaokrąglenia: panele 24 px, klawisze 16 px.
- Kolor tylko jako sygnał: wyciszony = jasnoczerwone tło + czerwona ikona + czerwona ukośna kreska (dla „Wycisz” bez kreski, ikona już przekreślona); ostatnio użyty = niebieska kropka w rogu; po akcji klawisz na chwilę odwraca kolory.
- Przełącznik motywu (słońce/księżyc) w prawym rogu nagłówka pierwszego panelu; domyślnie motyw systemu, wybór w `localStorage`, ustawiany w `<head>` przed rysowaniem.
- Bez panelu bocznego: panele grup na cały ekran, każdy z tytułem (`h2`: „Muzyka i dźwięk”, „Skróty”, „Własne”, „Aplikacje”) i liczbą przycisków. W poziomie sąsiednie małe grupy obok siebie, jeśli razem ≤ kolumny+2; niepełne rzędy wyśrodkowane. Wysokość klawiszy liczona w JS (min 58, max 240 px, +2 px zapasu na ramki), ikony i podpisy rosną z klawiszem, podpisy nigdy się nie zgniatają; gdy się nie mieści – przewijanie.
- WAŻNE: elementy przenoszone do nagłówka (przełącznik motywu, „Dodaj do ekranu”) trzymaj w stałej zmiennej – po `innerHTML = ''` `getElementById` ich nie znajdzie (u mnie dawało to czarny ekran w apce po obrocie).

## 5. Zachowanie
- Akcja po PUSZCZENIU palca, tylko gdy palec nadal jest na przycisku (`pointerdown` + `setPointerCapture`). Krótka wibracja.
- Przytrzymanie 0,65 s: Mikrofon/Deafen – popraw wskaźnik bez wysyłania; `url`/`empty` – edytor.
- „Zakończ” (`double: true`): dwa szybkie stuknięcia (≤ 0,7 s; pierwsze uzbraja – czerwona ramka, „Jeszcze raz”). Przytrzymanie 5 s: czerwone wypełnianie od lewej, potem zamyka wszystkie i pokazuje listę; puszczenie po > 0,6 s, a przed 5 s = anuluj.
- Edytor: „Adres strony” jako `type="text"` + `inputmode="url"` (nie `type="url"`), „Nazwa (opcjonalnie)”, „Okno prywatne w Brave”, Usuń / Anuluj / Zapisz; w poziomie pola obok siebie (zmieści się nad klawiaturą). Puste miejsca: przerywana ramka i „+”.

## 6. Apka i autostart
- PWA: `manifest.json` (fullscreen, landscape, ikony PNG 192/512 + maskable), `sw.js` z pustym `fetch`. Przycisk „Dodaj do ekranu” tylko w karcie Chrome (`beforeinstallprompt`, inaczej podpowiedź „⋮ → Dodaj do ekranu głównego”).
- Co 5 s `GET /version`: zmiana configu → przerysuj, zmiana plików → `location.reload()`. Wake Lock od startu (ekran nie gaśnie). Bez połączenia – zasłona i ponawianie co 3 s.
- Autostart na Macu: LaunchAgent `~/Library/LaunchAgents/<nazwa>.streamdeck.plist` (RunAtLoad, KeepAlive, `EnvironmentVariables` z PATH zawierającym katalog adb, logi do pliku). `start.command` / `stop.command` = `launchctl bootstrap/bootout gui/$(id -u) <plist>` (zrób je wykonywalne).

## 7. Pułapki
- Nie buduj natywnego APK – wystarcza PWA w Chrome.
- Sprawdzaj na telefonie: `adb exec-out screencap -p > shot.png` (obejrzyj), DevTools przez `adb forward tcp:9222 localabstract:chrome_devtools_remote`. Nie otwieraj wielu kart przez `am start`.
- Przy testach nie zamykaj moich aplikacji i nie wysyłaj prawdziwych akcji: „zamknij wszystkie” na sucho (tylko lista), stuknięcie „Zakończ” na pustym TextEdit, kliknięcia w UI na telefonie z podmienionym `fetch` – potem przeładuj stronę.
- Bezpieczeństwo: tylko 127.0.0.1, walidacja nazw plików i adresów, `subprocess` z listą argumentów.

Na koniec: uruchom serwer, otwórz deck na telefonie (`adb shell am start -a android.intent.action.VIEW -d http://localhost:8080 com.android.chrome`), zrób zrzut ekranu telefonu w poziomie i pokaż mi go, i powiedz krótko, co zrobiłeś i czego nie sprawdziłeś.
