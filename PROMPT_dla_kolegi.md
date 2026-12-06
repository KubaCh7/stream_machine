# Stream deck z telefonu (Android + Windows) – zbuduj od zera

Zbuduj mi "stream deck": telefon z Androidem podłączony kablem USB do komputera z Windows pokazuje ładne przyciski, a komputer wykonuje akcje (klawisze multimedialne, skróty, otwieranie aplikacji i stron, zamykanie aplikacji). Komunikacja wyłącznie po kablu przez `adb reverse` – serwer słucha tylko na 127.0.0.1, nic nie jest wystawione do sieci.

Zasady pracy:
- Odpowiadaj po polsku, krótko. Nie rób nic z gitem, chyba że poproszę.
- Przed czymkolwiek, co kasuje dane albo instaluje coś na telefonie/komputerze, krótko powiedz co i czekaj na moje OK. Kroki fizyczne na telefonie (np. „Zezwól na debugowanie USB”) opisz mi dokładnie.
- Testuj na prawdziwym telefonie, nie tylko w przeglądarce na PC.

## 0. Najpierw sprawdź środowisko
- Python 3 (serwer ma używać tylko biblioteki standardowej), ADB (`adb version`; jeśli brak – zaproponuj `winget install Google.PlatformTools`), `adb devices` (telefon ma być `device`; jeśli `unauthorized` – powiedz mi, żebym zaakceptował debugowanie USB).
- Model telefonu i Android: `adb shell getprop ro.product.model`, `ro.build.version.release`.
- Rozdzielczość: `adb shell wm size`, gęstość: `adb shell wm density`.
- Wersja Chrome na telefonie: `adb shell dumpsys package com.android.chrome | findstr versionName`. Jeśli Chrome jest stary (< 105), NIE używaj container queries (`cqh/cqw`), `color-mix()` ani innych nowości – rozmiary licz w JavaScript. (U mnie był Chrome 97 i bez tego podpisy na przyciskach znikały.)
- Zainstalowane aplikacje na PC: `Get-StartApps` (do przycisków z aplikacjami).

## 1. Pliki (folder `%USERPROFILE%\Desktop\streamdeck`)
`server.py`, `config.json`, `start.bat`, `stop.bat`, `web\index.html`, `web\manifest.json`, `web\sw.js`, `web\icons\` (ikony aplikacji PNG + ikona apki 192/512), `web\fonts\` (Manrope), `web\favicons\` (ikony stron).

## 2. Serwer `server.py` (tylko stdlib)
- `ThreadingHTTPServer` na `127.0.0.1:8080`, `allow_reuse_address = False` (drugi start ma się po prostu nie uruchomić).
- Wątek co 5 s: `adb reverse tcp:8080 tcp:8080` (żeby działało po przepięciu kabla). Wszystkie `subprocess` z `creationflags=CREATE_NO_WINDOW` (inaczej przy `pythonw` migają czarne okna).
- `config.json` czytany przy każdym żądaniu (zmiany bez restartu); zapis atomowy (plik tymczasowy + `os.replace`) pod blokadą.
- Endpointy:
  - `GET /` i pliki z `web/`; `/icons/<nazwa>.png`, `/fonts/<nazwa>.woff2`, `/favicons/<nazwa>.<png|ico|svg|jpg|webp|gif>` – nazwy tylko alfanumeryczne (bez wychodzenia z folderu), favicony z nagłówkiem `Content-Security-Policy: default-src 'none'`.
  - `GET /config` – tylko publiczne pola przycisków (label, icon, color, group, state, action, double; url/private tylko dla przycisków url/empty).
  - `GET /version` – `{web: max mtime plików web/, config: mtime config.json}` (do automatycznych aktualizacji).
  - `GET /state` – stany przełączników.
  - `POST /press/<i>` – wykonaj akcję, odpowiedz `{ok, state}`.
  - `POST /hold/<i>` – długie przytrzymanie „Zakończ” (zamknij wszystkie aplikacje).
  - `POST /button/<i>` – edycja własnego przycisku z telefonu: `{url, label, private}` albo `{clear: true}`; tylko dla akcji `url`/`empty`; limit 4 KB.
  - `POST /state/<mic|deaf>/toggle` – popraw wskaźnik bez wysyłania klawisza.
- Akcje:
  - `key`: wciskanie kombinacji przez `user32.keybd_event` Z KODEM SKANOWANIA (`MapVirtualKeyW`) i flagą extended dla klawiszy rozszerzonych. Nazwy: ctrl, shift, alt, win, enter, esc, tab, space, home/end/pageup/pagedown, strzałki, f1–f24, a–z, 0–9, play_pause, next, prev, vol_up, vol_down, mute.
  - `open`: `os.startfile(target)`; `target` może być listą (otwiera kilka rzeczy naraz). Aplikacje MSIX/Store przez `shell:AppsFolder\<AppID>` (AppID z `Get-StartApps`).
  - `url`: otwiera stronę w Brave w oknie prywatnym (`brave.exe --incognito <url>`; ścieżka z rejestru `App Paths\brave.exe`; jeśli brak Brave – domyślna przeglądarka). Popen z listą argumentów, bez powłoki. Walidacja adresu: dopisz `https://` gdy brak schematu, przepuść tylko http/https, host tylko `[a-z0-9.-]` (lub IPv6 w nawiasach), port musi być liczbą (np. `javascript:alert(1)` ma być odrzucone), bez spacji/cudzysłowów.
  - `empty`: puste miejsce (błąd przy naciśnięciu).
  - `endtask`: stuknięcie zamyka aplikację na wierzchu (wszystkie okna jej procesu), przytrzymanie 5 s zamyka wszystkie otwarte aplikacje. ŁAGODNIE: `PostMessage(WM_CLOSE)` (jak „X”, aplikacja może zapytać o zapis), bez zabijania procesów. Okna jak w Alt+Tab: widoczne, bez właściciela, bez `WS_EX_TOOLWINDOW`, nie „cloaked” (DWM), z tytułem, nie klasy powłoki (Progman, WorkerW, Shell_TrayWnd…). Chronione (nigdy nie zamykać): explorer.exe (poza oknami folderów `CabinetWClass`), dwm, csrss, winlogon, LockApp, SearchHost, StartMenuExperienceHost, ShellExperienceHost, TextInputHost, ctfmon, SecurityHealth*, sihost, RuntimeBroker, Widgets, python/pythonw (ten serwer), adb, conhost; plus lista `zostaw` z configu. Okna, do których nie ma dostępu (programy jako admin) – pomijać.
- Stany:
  - `mic`/`deaf`: Discord nie daje odczytu stanu, więc serwer pamięta go po kliknięciach (deafen wycisza też mikrofon; kliknięcie mikrofonu w czasie deafenu zdejmuje oba).
  - `pcmute`: PRAWDZIWY stan z Windows przez Core Audio (`IMMDeviceEnumerator` → `GetDefaultAudioEndpoint(eRender)` → `Activate(IAudioEndpointVolume)` → `GetMute`) przez ctypes/COM, bez dodatkowych bibliotek.
- Ikony stron: po zapisie adresu w tle pobierz ikonę Z TEJ SAMEJ STRONY (bez usług typu Google): kolejno `apple-touch-icon`, ikona SVG, `rel=icon` (największy `sizes`), na końcu `/favicon.ico`; limity rozmiaru (strona 400 KB, ikona 300 KB), timeout 6 s; zapisz jako `web/favicons/<sha1(host)[:12]>.<ext>` i ustaw `icon: "fav:<plik>"` (tylko jeśli adres w przycisku się w międzyczasie nie zmienił).

## 3. `config.json`
```json
{
  "port": 8080, "columns_landscape": 7, "columns_portrait": 3, "zostaw": [],
  "buttons": [
    {"group": "media", "label": "Poprzedni", "icon": "prev", "action": "key", "keys": ["prev"]},
    {"group": "media", "label": "Play / Pauza", "icon": "play_pause", "action": "key", "keys": ["play_pause"]},
    {"group": "media", "label": "Następny", "icon": "next", "action": "key", "keys": ["next"]},
    {"group": "media", "label": "Ciszej", "icon": "vol_down", "action": "key", "keys": ["vol_down"]},
    {"group": "media", "label": "Głośniej", "icon": "vol_up", "action": "key", "keys": ["vol_up"]},
    {"group": "media", "label": "Wycisz PC", "icon": "mute", "action": "key", "keys": ["mute"], "state": "pcmute"},
    {"group": "akcje", "label": "Mikrofon", "icon": "mic", "action": "key", "keys": ["pageup"], "state": "mic"},
    {"group": "akcje", "label": "Deafen", "icon": "headphones", "action": "key", "keys": ["pagedown"], "state": "deaf"},
    {"group": "akcje", "label": "Pulpit", "icon": "desktop", "action": "key", "keys": ["win", "d"]},
    {"group": "akcje", "label": "Zakończ", "icon": "endtask", "action": "endtask", "double": true},
    {"group": "wlasne", "label": "Strona", "icon": "globe", "action": "url", "url": "", "private": true},
    {"group": "wlasne", "label": "Pusty", "icon": "plus", "action": "empty"},
    {"group": "wlasne", "label": "Pusty", "icon": "plus", "action": "empty"},
    {"group": "apki", "label": "Spotify", "icon": "app:spotify", "action": "open", "target": "spotify:"}
  ]
}
```
Grupę „apki” wypełnij aplikacjami, które NAPRAWDĘ są na moim komputerze (sprawdź `Get-StartApps`, zapytaj mnie które chcę). Mikrofon/Deafen wysyłają Page Up / Page Down – powiedz mi, żebym raz przypisał je w Discordzie (Ustawienia → Skróty klawiszowe → Przełącz wyciszenie / Przełącz wyciszenie dźwięku), wtedy działają globalnie.

Ikony aplikacji: wyciągnij prawdziwe ikony 256 px z przezroczystością przez `IShellItemImageFactory` (PowerShell + C# `Add-Type`, `SHCreateItemFromParsingName("shell:AppsFolder\<AppID>")`, odwrócenie DIB i „un-premultiply” alfy) do `web\icons\<nazwa>.png`. Obejrzyj wynik (zrób arkusz podglądu), zanim pójdziesz dalej.

## 4. Wygląd (`web/index.html`, jeden plik, czysty HTML/CSS/JS)
- Czcionka **Manrope** (licencja OFL) – pobierz woff2 latin + latin-ext z Fontsource (cdn.jsdelivr.net/fontsource/fonts/manrope:vf) do `web/fonts`, `@font-face` z `unicode-range` (polskie znaki!), `preload`.
- Ikony akcji: **Phosphor Icons duotone** (licencja MIT, `@phosphor-icons/core@2/assets/duotone/*.svg` z jsdelivr), wklejone jako inline SVG z `fill="currentColor"`: skip-back, play-pause, skip-forward, speaker-low, speaker-high, speaker-slash, microphone, headphones, monitor, x-circle (Zakończ), globe, plus-circle, sun, moon. Licencje zapisz w `web/fonts/LICENCJE.txt`.
- Styl „achromatyczny”: bez koloru w ramie, bez gradientów, poświat i cieni. Jasny: tło #f2f4f7, panele białe z ramką 1px #e6e6e6, klawisze #f2f4f7, tekst #0a0a0a, szary #6b6b6b. Ciemny: tło #0b0c0e, panele #141518, klawisze #1e2024, tekst #f2f3f5. Zaokrąglenia: panele 24 px, klawisze 16 px.
- Kolor tylko jako sygnał: stan „wyciszony” = jasnoczerwone tło klawisza + czerwona ikona + czerwona ukośna kreska przez ikonę (dla „Wycisz PC” bez kreski, bo ikona już jest przekreślona); ostatnio użyty przycisk = mała niebieska kropka w rogu; po akcji klawisz na chwilę odwraca kolory (ciemny↔jasny).
- Przełącznik motywu (słońce/księżyc) – mały okrągły przycisk w prawym rogu nagłówka pierwszego panelu; domyślnie motyw systemu, wybór w `localStorage`, ustawiany skryptem w `<head>` przed narysowaniem (bez mrugnięcia).
- Bez panelu bocznego: same panele grup na całym ekranie. Każda grupa to panel z tytułem (`h2`, np. „Muzyka i dźwięk”, „Skróty”, „Własne”, „Aplikacje”) i liczbą przycisków.
- Układ: w poziomie małe sąsiednie grupy stoją obok siebie w jednej linii, jeśli razem mają ≤ kolumny+2 przycisków (np. Skróty 4 + Własne 3); niepełne rzędy wyśrodkowane. Wysokość klawiszy liczona w JS tak, żeby wszystko wypełniło ekran (min 58 px, max 240 px), ikony i podpisy rosną z klawiszem; jeśli się nie mieści – panel główny się przewija (podpisy nigdy się nie zgniatają: `flex: none`). Uwaga na zaokrąglenia ramek (dodaj 2 px zapasu, inaczej pojawia się zbędny pasek przewijania).
- WAŻNE: elementy przenoszone do nagłówka (przełącznik motywu, „Dodaj do ekranu”) trzymaj w stałej zmiennej JS. Po `deck.innerHTML = ''` są odpięte i `getElementById` ich nie znajdzie – u mnie przez to apka na pełnym ekranie (drugie rysowanie po obrocie) pokazywała czarny ekran.
- Testuj wygląd na rozmiarze prawdziwego telefonu w poziomie i w pionie (np. 800×360 i 360×780 CSS px – dobierz do rozdzielczości i gęstości jego ekranu).

## 5. Zachowanie przycisków
- Akcja dopiero po PUSZCZENIU palca i tylko gdy palec nadal jest na przycisku (`pointerdown` + `setPointerCapture`, `pointerup` sprawdza położenie). Wciśnięcie: lekkie zmniejszenie, krótka wibracja.
- Przytrzymanie 0,65 s: na Mikrofonie/Deafenie – popraw wskaźnik bez wysyłania klawisza (podwójna wibracja); na przyciskach `url`/`empty` – otwórz edytor.
- „Zakończ” (`double: true`): działa dopiero przy DWÓCH szybkich stuknięciach (≤ 0,7 s; pierwsze tylko uzbraja – czerwona ramka i napis „Jeszcze raz”). Przytrzymanie 5 s: klawisz zapełnia się na czerwono od lewej, potem zamyka wszystkie aplikacje i pokazuje na dole listę zamkniętych; puszczenie po > 0,6 s, a przed 5 s = anuluj.
- Edytor własnego przycisku (okienko): pole „Adres strony” jako `type="text"` z `inputmode="url"` (NIE `type="url"`, bo blokuje wpis bez `https://`), „Nazwa (opcjonalnie)”, „Okno prywatne w Brave” (domyślnie tak), przyciski Usuń / Anuluj / Zapisz; w poziomie pola obok siebie, żeby zmieściło się nad klawiaturą. Puste miejsca mają przerywaną ramkę i „+”.

## 6. Apka na ekran główny i reszta
- PWA: `manifest.json` (display fullscreen, orientation landscape, ikony PNG 192 i 512 + maskable), `sw.js` z pustym handlerem `fetch` (bez cache). Przycisk „Dodaj do ekranu” w nagłówku tylko w karcie Chrome (`beforeinstallprompt` → `prompt()`; gdy niedostępne – podpowiedź „⋮ → Dodaj do ekranu głównego”), w zainstalowanej apce ukryty.
- Automatyczne aktualizacje: co 5 s `GET /version`; zmiana configu → przerysuj, zmiana plików strony → `location.reload()`.
- Ekran nie gaśnie: Wake Lock od razu po starcie i ponownie po zdjęciu blokady / powrocie na wierzch.
- Brak połączenia: zasłona „Brak połączenia z komputerem” i ponawianie co 3 s.
- Na Windows: `start.bat` uruchamia `pythonw server.py` (bez okna), `stop.bat` zamyka proces po linii poleceń, skrót do `pythonw server.py` w folderze Autostart (startuje sam po zalogowaniu).

## 7. Pułapki (nauczone na moim telefonie)
- Nie buduj natywnego APK – PWA w Chrome wystarcza (MIUI i podobne potrafią blokować `adb install`).
- Do sprawdzania na telefonie: zrzut `adb exec-out screencap -p > plik.png` (obejrzyj go), DevTools przez `adb forward tcp:9222 localabstract:chrome_devtools_remote`. Nie otwieraj dziesiątek kart przez `am start` (u mnie zawiesiło to apkę na słabym telefonie).
- Przy testach NIE zamykaj moich aplikacji i nie wysyłaj prawdziwych akcji: „Zakończ wszystkie” testuj w trybie na sucho (tylko lista), stuknięcie „Zakończ” na pustym Notatniku, kliknięcia w UI na telefonie z podmienionym `fetch` – a po teście przeładuj stronę.
- Bezpieczeństwo: tylko 127.0.0.1, walidacja nazw plików i adresów, `Popen` z listą argumentów (bez `shell=True` dla danych z telefonu).

Na końcu: uruchom serwer w tle, otwórz deck na telefonie (`adb shell am start -a android.intent.action.VIEW -d http://localhost:8080 com.android.chrome`), zrób zrzut ekranu telefonu w poziomie i pokaż mi go, i powiedz krótko, co zrobiłeś i czego nie sprawdziłeś.
