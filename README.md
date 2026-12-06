# stream_machine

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

Exe buduje się z kodu tak (PyInstaller):
```
pyinstaller --onefile --noconsole --name Deck --icon ustawienia.ico server.py
pyinstaller --onefile --noconsole --name "Deck ustawienia" --icon ustawienia.ico ustawienia.pyw
```

## macOS

1. W Terminalu: `xcode-select --install` (daje `python3`), potem ADB: `brew install android-platform-tools` (Homebrew: [brew.sh](https://brew.sh)).
2. Rozpakuj zip. Pliki `.command` pobrane z internetu macOS za pierwszym razem blokuje: kliknij **prawym przyciskiem → Otwórz → Otwórz**. Albo raz w Terminalu, w folderze decka: `xattr -dr com.apple.quarantine .`
3. Uruchom `start.command` (wyłączasz `stop.command`).
4. Daj zgody w **Ustawienia systemowe → Prywatność i ochrona**:
   - **Dostępność**: Terminal (bez tego nie działają skróty klawiszowe ani play/pauza),
   - **Automatyzacja**: Terminal → System Events (zamykanie aplikacji przyciskiem „Zakończ”).
5. Na telefonie otwórz `http://localhost:8080` albo zainstaluj `Deck.apk`.

Na Macu przycisk „Pulpit” (Win+D) robi „Pokaż biurko” (F11), a „Zakończ” zamyka aplikacje jak Cmd+Q.

## Ustawienia przycisków

`ustawienia.pyw` (Windows) albo `ustawienia.command` (macOS) otwiera okno, w którym przeciągasz przyciski, zmieniasz ikony, kolory i dodajesz własne strony. Zmiany od razu trafiają do `config.json`, a telefon sam je wczytuje. Deck działa bez tego okna.

Przyciski aplikacji w `config.json`: `target` to cel na Windowsie, `target_mac` nazwa aplikacji na Macu (np. `"Visual Studio Code"`). Adresy typu `spotify:`, `discord:`, `steam://` działają na obu systemach.

## Pliki

| Plik | Co to |
| --- | --- |
| `server.py` | serwer decka (Windows i macOS) |
| `mac.py` | akcje na macOS (osascript) |
| `config.json` | przyciski |
| `web/` | wygląd decka na telefonie |
| `ustawienia.pyw`, `ustawienia.html` | okno ustawień |
| `android/` | apka na telefon (pełny ekran na `localhost:8080`) |
| `uchwyt/` | uchwyt na telefon do druku 3D |
