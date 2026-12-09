# stream_machine

> **Nowość: wersja łączona kodem QR przez Wi‑Fi** ([stream_machine_qr](https://github.com/KubaCh7/stream_machine_qr)). Na Macu instalujesz i aktualizujesz ją jednym poleceniem w Terminalu (telefon na kablu):
>
> ```
> bash -c "$(curl -fsSL https://raw.githubusercontent.com/KubaCh7/stream_machine_qr/main/instaluj.sh)"
> ```

Stream deck z telefonu z Androidem: telefon podłączony kablem USB pokazuje przyciski, a komputer wykonuje akcje (muzyka, głośność, mikrofon i deafen w Discordzie, pulpit, otwieranie aplikacji i stron, zamykanie aplikacji). Działa na **Windowsie i macOS**.

<p align="center">
  <a href="https://github.com/KubaCh7/stream_machine/releases/latest/download/stream_machine-windows.zip"><img alt="Pobierz dla Windows (exe)" src="https://img.shields.io/badge/Pobierz-Windows%20(exe)-0078d4?style=for-the-badge&logo=windows&logoColor=white"></a>
  &nbsp;
  <a href="https://github.com/KubaCh7/stream_machine/releases/latest/download/stream_machine.zip"><img alt="Pobierz dla macOS (i Windows z Pythonem)" src="https://img.shields.io/badge/Pobierz-macOS-2ea44f?style=for-the-badge&logo=apple&logoColor=white"></a>
  &nbsp;
  <a href="https://github.com/KubaCh7/stream_machine/releases/latest/download/Deck.apk"><img alt="Pobierz apkę na telefon" src="https://img.shields.io/badge/Pobierz-apka%20na%20telefon%20(APK)-3ddc84?style=for-the-badge&logo=android&logoColor=white"></a>
</p>

Połączenie idzie tylko po kablu (`adb reverse`), serwer słucha wyłącznie na `127.0.0.1`, więc nic nie jest wystawione do sieci. Serwer to sam Python, bez dodatkowych bibliotek.

## Co jest potrzebne

- Telefon z Androidem z włączonym **debugowaniem USB** (Ustawienia → O telefonie → 7× „Numer kompilacji”, potem Opcje programisty → Debugowanie USB) i kabel.
- **ADB** na komputerze, a na Macu też **Python 3** (na Windowsie z wersją exe Python nie jest potrzebny).

## Windows

**Wersja exe (bez Pythona):** pobierz `stream_machine-windows.zip` (niebieski przycisk).

1. Zainstaluj ADB: w PowerShellu `winget install Google.PlatformTools`.
2. Rozpakuj zip, podłącz telefon, na telefonie zezwól na debugowanie USB.
3. Kliknij dwa razy **`Deck.exe`**: deck działa w tle, bez okna (drugi dwuklik powie, że już działa). Wyłączasz `stop.bat`.
   Windows może za pierwszym razem ostrzec „Nieznany wydawca” (exe nie jest podpisany): **Więcej informacji → Uruchom mimo to**.
4. **`Deck ustawienia.exe`** otwiera okno do układania przycisków.
5. Na telefonie otwórz w Chrome `http://localhost:8080` albo zainstaluj `Deck.apk`.

Autostart: skrót do `Deck.exe` w folderze `shell:startup` (Win+R → `shell:startup`).

**Z Pythonem:** zamiast exe możesz mieć [Pythona](https://www.python.org/downloads/) i uruchamiać `start.bat` / `ustawienia.pyw`.

**Automatyczne aktualizacje:** deck odpalony z Pythona (`start.bat`) w folderze z `git clone` po starcie i potem raz na 24 godziny robi `git pull` (albo od razu: Ustawienia → **Aktualizacje → Sprawdź**). Zmiany w wyglądzie wchodzą na telefon od razu, a po zmianach w kodzie deck sam się restartuje. Wyłączasz przełącznikiem w tej samej sekcji. Deck.exe się nie aktualizuje.

**Gesty z kamery (opcjonalne):** Ustawienia → **Gesty z kamery**. Przednia kamera telefonu śledzi dłoń (MediaPipe Hand Landmarker, 21 punktów), dłoń trzymasz ok. 30-60 cm od telefonu:
- jak w BMW: kółko palcem wskazującym zgodnie z zegarem = głośniej, przeciwnie = ciszej (krok co 60°, pierwszy po prawie pełnym kółku),
- pięść z kciukiem w prawo i płynny ruch ręki w prawo = następny utwór, kciuk w lewo i ruch w lewo = poprzedni (powrót ręki się nie liczy),
- znak V (dwa palce) przytrzymany ok. 0,6 s = pauza / graj.
- pięść i ruch w górę i w dół = przycisk decka wybrany w Ustawieniach → Gesty z kamery → **Pięść** (apka albo strona; strony otwierają się w prywatnym oknie Brave, jeśli tak ustawione w przycisku).

Gest działa tylko, gdy dłoń jest blisko telefonu i chwilę była w kadrze; zielona kropka w lewym dolnym rogu rośnie, gdy dłoń jest widoczna. Kółko zmienia głośność Spotify albo całego komputera (wybór w tej samej sekcji). Przy pierwszym włączeniu komputer pobiera model (ok. 23 MB, stałe wersje ze sprawdzaniem sum SHA-256) do folderu `mediapipe/`. Wibracje wyłączasz w **Po kliknięciu → Wibracje**. **Test gestów** (Ustawienia → Gesty z kamery → Testuj, albo stuknięcie kropki) pokazuje podgląd kamery, szkielet dłoni i co deck widzi; tam też czułość i czym liczyć. **Komputer** (domyślnie w Auto, gdy się da): telefon wysyła przez kabel małe klatki JPEG, a komputer liczy dłoń pakietem `mediapipe` dla Pythona (~10 ms na klatkę, ok. 30 klatek/s nawet na słabym telefonie). Pakiet deck instaluje sam po wybraniu "Komputer" (`pip install mediapipe`, ok. 100 MB); bez niego liczy telefon (GPU albo procesor, Auto mierzy oba).

**Bezpieczeństwo:** serwer słucha tylko na `127.0.0.1`, odrzuca zapytania z obcym `Host`/`Origin` (DNS rebinding) i każdy POST bez nagłówka `X-Deck`, więc strona otwarta w przeglądarce na komputerze nie naciśnie przycisków decka. Apka na telefonie trzyma w sobie tylko deck z komputera, inne adresy otwiera w przeglądarce.

Exe buduje się z kodu tak (PyInstaller):
```
pyinstaller --onefile --noconsole --name Deck --icon ustawienia.ico server.py
pyinstaller --onefile --noconsole --name "Deck ustawienia" --icon ustawienia.ico ustawienia.pyw
```

## Suwak głośności Spotify (Premium)

Suwak na decku domyślnie steruje Spotify. Bez logowania ścisza Spotify w mikserze Windowsa (pasek w aplikacji Spotify stoi). Z Premium może ruszać ten sam pasek co w Spotify:

1. [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) → **Create app**, Redirect URI: `http://127.0.0.1:8080/spotify/callback`, zaznacz **Web API**, zapisz i skopiuj **Client ID**.
2. Deck ustawienia → **Muzyka i głośność** → wklej Client ID → **Połącz** → zaloguj się do Spotify.

Tokeny leżą w `spotify_token.json` obok `config.json` (nie idą do gita). Rozłączasz tym samym przyciskiem.

## macOS

1. W Terminalu: `xcode-select --install` (daje `python3`), potem ADB: `brew install android-platform-tools` (Homebrew: [brew.sh](https://brew.sh)).
2. Rozpakuj zip. Pliki `.command` pobrane z internetu macOS za pierwszym razem blokuje: kliknij **prawym przyciskiem → Otwórz → Otwórz**. Albo raz w Terminalu, w folderze decka: `xattr -dr com.apple.quarantine .`
   Autostart po włączeniu Maca: raz kliknij `autostart.command` (albo w Terminalu `./autostart.command`). Deck wtedy sam startuje po zalogowaniu i sam wstaje, gdyby padł. Wyłączenie autostartu: `./autostart.command --off`.
3. Uruchom `start.command` (wyłączasz `stop.command`).
4. Daj zgody w **Ustawienia systemowe → Prywatność i ochrona**:
   - **Dostępność**: Terminal (bez tego nie działają skróty klawiszowe ani play/pauza),
   - **Automatyzacja**: Terminal → System Events (zamykanie aplikacji przyciskiem „Zakończ”).
5. Na telefonie otwórz `http://localhost:8080` albo zainstaluj `Deck.apk`.

Na Macu przycisk „Pulpit” (Win+D) robi „Pokaż biurko” przez Mission Control (bez zgody Dostępność, F11 tylko zapasowo). Widżet „teraz gra”, play, następny, poprzedni, przewijanie i suwak „tylko Spotify” sterują Spotify przez AppleScript: za pierwszym razem macOS zapyta o zgodę na sterowanie Spotify (Automatyzacja), kliknij OK. „Zakończ” zamyka aplikacje jak Cmd+Q. Zamiast Brave jest **Safari**: przycisk Brave pokazuje się jako Safari z jego ikoną, a strony otwierają się w Safari (prywatne w oknie prywatnym, do tego potrzebna zgoda Dostępność).

## Ustawienia przycisków

`ustawienia.pyw` (Windows) albo `ustawienia.command` (macOS) otwiera okno ustawień. Widzisz w nim podgląd decka: kliknij przycisk, a z boku otworzy się panel z krótką listą (Nazwa, Co robi, Ikona, Kolor, Grupa, Usuń). Kafelek **„+ Dodaj”** na końcu każdej grupy dodaje przycisk w dwóch krokach: **Co ma robić?** (aplikacja z komputera albo strona) → **Wygląd** (nazwa i ikona podpowiedziane same). Po każdej zmianie pojawia się **Cofnij**. Opcje całego decka (motyw, styl, rzędy aplikacji, błyski, kolejność grup, kolumny) są pod przyciskiem z suwakami. Zmiany od razu trafiają do `config.json`, a telefon sam je wczytuje. Deck działa bez tego okna.

**Wygląd decka („Widżety”):** u góry widżety Muzyka, Skróty (mikrofon, deafen ze stanem w słowach) i Baterie (pierścienie jak w iPhonie), niżej aplikacje i strony jako ikonki. Baterie czyta serwer raz na minutę, tylko gdy telefon jest podłączony: myszki/klawiatury/słuchawki Logitech z działającego G HUB oraz słuchawki SteelSeries Arctis Nova Pro Wireless ze stacji bazowej (Windows).

**„Teraz gra” (opcjonalnie lżej):** widżet muzyki pokazuje utwór, okładkę i suwak do przewijania. Działa od razu przez wbudowany PowerShell (ok. 90 MB RAM, gdy telefon jest podłączony). Z oficjalnymi pakietami PyWinRT od Microsoftu bierze ok. 15 MB:

```
python -m pip install --user winrt-runtime winrt-Windows.Media.Control winrt-Windows.Foundation winrt-Windows.Storage.Streams
```

**Ustawienia na telefonie:** przycisk z suwakami w prawym górnym rogu decka otwiera to samo okno ustawień (adres `http://localhost:8080/ustawienia`), dopasowane do małego ekranu. Opcja **Rzędy aplikacji na ekranie** mówi, ile rzędów aplikacji widać od razu; resztę widać po przewinięciu decka w dół.

**Z telefonu:** stuknij puste miejsce (albo przytrzymaj własny przycisk) i wybierz zakładkę **Strona** albo **Aplikacja**. W zakładce Aplikacja jest lista programów z komputera: stuknięcie dodaje przycisk z ikoną tej apki. Gdy zajmiesz ostatnie puste miejsce, w grupie pojawia się nowe.

**Podgląd Claude:** stuknij pigułkę Claude albo pomarańczowy pasek, a otworzy się rozmowa: co napisałeś, co odpisał Claude i jakich narzędzi używa (odświeża się co 2 s). Przycisk **Apka Claude** otwiera aplikację Claude na telefonie. Podgląd czyta plik rozmowy Claude Code z `~/.claude` na komputerze, który podają hooki.

**Stan Claude Code:** przy napisie „Aplikacje” widać pigułkę „Claude pracuje · 2:13” albo „Claude skończył”. „Skończył” znika po stuknięciu albo gdy przejdziesz na komputerze do okna Claude. Gdy Claude prosi o zatwierdzenie, z góry zjeżdża pomarańczowy pasek, a telefon wibruje. Stuknięcie paska go chowa. Pigułka jest na środku nad aplikacjami. Stan wysyłają hooki w `~/.claude/settings.json` (`UserPromptSubmit`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `Notification`, `PreToolUse` dla `AskUserQuestion|ExitPlanMode`, `Stop`, `StopFailure`, `SessionEnd`). Na każdym komputerze dodajesz je raz: `python3 dodaj_hooki_claude.py` (na Windowsie `python`). Skrypt niczego nie kasuje, a kopię zapisuje jako `settings.json.bak`. Każdy hook działa w tle i wysyła:

```
curl -s -m 2 -X POST "http://127.0.0.1:8080/claude?e=working&t=$(date +%s%3N)" -H "X-Deck-Claude: 1" --data-binary @- >/dev/null 2>&1 || true
```

(`e` = `working`, `permission`, `ask`, `stop`, `idle`, `end` albo `seen`; pole `async` hooka ustawione na `true`).

Przyciski aplikacji w `config.json`: `target` to cel na Windowsie, `target_mac` nazwa aplikacji na Macu (np. `"Visual Studio Code"`). Adresy typu `spotify:`, `discord:`, `steam://` działają na obu systemach.

## Pliki

| Plik | Co to |
| --- | --- |
| `server.py` | serwer decka (Windows i macOS) |
| `mac.py` | akcje na macOS (osascript) |
| `apki.py` | lista aplikacji z komputera i ich ikony (okno ustawień) |
| `panel.py` | logika ustawień (okno na komputerze i `/ustawienia` na telefonie) |
| `baterie.py` | baterie bezprzewodowych urządzeń (Logitech przez G HUB, SteelSeries Arctis Nova Pro przez stację bazową) |
| `dodaj_hooki_claude.py` | dopisuje hooki Claude Code do `~/.claude/settings.json` (stan Claude na decku) |
| `muzyka.py` | „teraz gra” (tytuł, okładka, pozycja) i przewijanie z sesji multimediów Windowsa; najlepiej z PyWinRT (niżej) |
| `glosnosc_apki.py` | głośność jednej aplikacji (Spotify) jak w Mikserze głośności Windowsa; suwak decka może sterować tylko nią |
| `config.json` | przyciski |
| `web/` | wygląd decka na telefonie |
| `ustawienia.pyw`, `ustawienia.html` | okno ustawień |
| `android/` | apka na telefon (pełny ekran na `localhost:8080`) |
| `uchwyt/` | uchwyt na telefon do druku 3D |
