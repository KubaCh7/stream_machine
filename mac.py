"""
Akcje decka na macOS (bez dodatkowych bibliotek: osascript + AppleScript/JXA).
Wszystko przez subprocess z lista argumentow, bez powloki.

Uprawnienia: klawisze i klawisze multimedialne wymagaja zgody w
Ustawienia systemowe > Prywatnosc i ochrona > Dostepnosc (dla Terminala albo python3),
a zamykanie aplikacji: > Automatyzacja > System Events.
"""
import re
import subprocess

# Kody klawiszy macOS (kVK_*)
KEYCODE = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40,
    "n": 45, "m": 46,
    "enter": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101,
    "f10": 109, "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64,
    "f18": 79, "f19": 80, "f20": 90,
}
MODS = {"ctrl": "control down", "shift": "shift down", "alt": "option down", "win": "command down",
        "cmd": "command down"}
MEDIA = {"play_pause": 16, "next": 17, "prev": 18}          # NX_KEYTYPE_*
VOLUME = {"vol_up": 6, "vol_down": -6}                     # krok glosnosci w % (0-100)

# Nigdy nie zamykamy: system, ten serwer i to, co go uruchomilo
CHRONIONE = {"finder", "dock", "systemuiserver", "controlcenter", "notificationcenter", "loginwindow",
             "windowserver", "python", "python3", "terminal", "spotlight"}


def osa(script, *argv, js=False, timeout=8):
    cmd = ["osascript"] + (["-l", "JavaScript"] if js else []) + ["-e", script, *argv]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise ValueError((r.stderr or "osascript: blad").strip()[:200])
    return r.stdout.strip()


# Klawisz multimedialny (jak na klawiaturze Maca): zdarzenie NSSystemDefined, subtype 8
MEDIA_JXA = """
ObjC.import('Cocoa');
ObjC.import('CoreGraphics');
function run(argv) {
  var code = parseInt(argv[0]);
  [0xa, 0xb].forEach(function (state) {
    var e = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
      14, $.NSMakePoint(0, 0), state << 8, 0, 0, null, 8, (code << 16) | (state << 8), -1);
    $.CGEventPost(0, e.CGEvent);
  });
}
"""


def media_key(name):
    osa(MEDIA_JXA, str(MEDIA[name]), js=True)


def change_volume(step):
    osa("on run argv\nset v to output volume of (get volume settings)\n"
        "set volume output volume (v + (item 1 of argv as integer))\nset volume output muted false\nend run",
        str(step))


def toggle_mute():
    osa("set volume output muted (not (output muted of (get volume settings)))")


def audio(level=None):
    """Glosnosc (0-100) i wyciszenie wyjscia dzwieku; z level ustawia glosnosc (suwak na decku)."""
    try:
        if level is not None:
            osa("on run argv\nset volume output volume (item 1 of argv as integer)\nend run", str(int(max(0, min(100, float(level))))))
        r = osa("set s to get volume settings\nreturn ((output volume of s) as text) & \",\" & ((output muted of s) as text)", timeout=3)
        v, m = (r or "0,false").split(",")
        return {"level": int(float(v)) if v.strip().replace(".", "").isdigit() else 0, "muted": m.strip() == "true"}
    except Exception:
        return {"level": 0, "muted": False}


def system_muted():
    try:
        return osa("output muted of (get volume settings)", timeout=3) == "true"
    except Exception:
        return False


MISSION_CONTROL = ("/System/Applications/Mission Control.app/Contents/MacOS/Mission Control",
                   "/Applications/Mission Control.app/Contents/MacOS/Mission Control")


def pokaz_biurko():
    """"Pokaz biurko" przez Mission Control z argumentem 1 (bez wciskania F11, bez zgody Dostepnosc).
    Drugie wywolanie przywraca okna, tak jak Win+D na Windowsie."""
    import os
    for p in MISSION_CONTROL:
        if os.path.isfile(p):
            subprocess.Popen([p, "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def press_keys(names):
    keys = [n.lower() for n in names]
    if len(keys) == 1 and keys[0] in MEDIA:
        return media_key(keys[0])
    if len(keys) == 1 and keys[0] in VOLUME:
        return change_volume(VOLUME[keys[0]])
    if keys == ["mute"]:
        return toggle_mute()
    if sorted(keys) == ["d", "win"]:           # Win+D (pulpit) = na Macu "Pokaz biurko"
        if pokaz_biurko():
            return
        keys = ["f11"]                         # zapasowo klawisz F11 (wymaga zgody Dostepnosc)
    mods = [MODS[k] for k in keys if k in MODS]
    main = [k for k in keys if k not in MODS]
    if len(main) != 1 or main[0] not in KEYCODE:
        raise ValueError("Nieobslugiwany skrot na macOS: " + "+".join(names))
    osa("on run argv\ntell application \"System Events\"\nset m to {}\n"
        "repeat with i from 2 to (count of argv)\nset x to item i of argv as text\n"
        "if x is \"command down\" then set end of m to command down\n"
        "if x is \"control down\" then set end of m to control down\n"
        "if x is \"option down\" then set end of m to option down\n"
        "if x is \"shift down\" then set end of m to shift down\nend repeat\n"
        "key code (item 1 of argv as integer) using m\nend tell\nend run",
        str(KEYCODE[main[0]]), *mods)


def _open(args):
    r = subprocess.run(["open", *args], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise ValueError((r.stderr or "Nie udalo sie otworzyc").strip()[:200])


def open_url(url, private):
    """Na Macu strony otwiera Safari; "prywatne" w oknie prywatnym (Cmd+Shift+N, potrzebna zgoda Dostepnosc)."""
    if private:
        try:
            osa('on run argv\ntell application "Safari" to activate\ndelay 0.3\n'
                'tell application "System Events" to keystroke "n" using {command down, shift down}\ndelay 0.5\n'
                'tell application "Safari" to set URL of front document to (item 1 of argv)\nend run', url)
            return
        except Exception:
            pass   # bez zgody na Dostepnosc: zwykle okno Safari
    _open(["-a", "Safari", url])


def open_target(t):
    """Aplikacja po nazwie ("Spotify", "Visual Studio Code") albo adres z protokolem ("spotify:", "steam://...")."""
    t = str(t).strip()
    if t.lower() in ("brave", "brave browser"):
        t = "Safari"           # na Macu zamiast Brave jest Safari
    if t.lower().startswith("shell:"):
        raise ValueError("Ten przycisk jest z Windowsa: dopisz mu \"target_mac\" w config.json")
    if re.match(r"^[a-z][a-z0-9+.-]*:", t, re.I):
        _open([t])
    else:
        _open(["-a", t])


# ---------------- Zakoncz ----------------
APPS_JXA = """
function run(argv) {
  var ps = Application('System Events').applicationProcesses.whose({backgroundOnly: false});
  var n = ps.name(), b = ps.bundleIdentifier(), f = ps.frontmost();
  return JSON.stringify(n.map(function (x, i) { return {exe: x, id: b[i] || '', front: f[i]}; }));
}
"""
QUIT_JXA = "function run(argv) { argv.forEach(function (id) { try { Application(id).quit(); } catch (e) {} }); }"


def app_windows():
    import json
    return json.loads(osa(APPS_JXA, js=True) or "[]")


def chronione(w, zostaw=()):
    name = (w.get("exe") or "").lower()
    if not name or not w.get("id"):
        return True
    return name in CHRONIONE or name in {z.lower().removesuffix(".app") for z in zostaw}


def zamknij(okna):
    """Lagodnie, jak Cmd+Q: aplikacja moze jeszcze zapytac o zapis."""
    ids = [w["id"] for w in okna if re.fullmatch(r"[A-Za-z0-9.\-]+", w["id"])]
    if ids:
        osa(QUIT_JXA, *ids, js=True, timeout=15)


def zakoncz_aktywna(zostaw=(), dry=False):
    akt = next((w for w in app_windows() if w["front"]), None)
    if not akt or chronione(akt, zostaw):
        raise ValueError("Brak aktywnej aplikacji do zamkniecia")
    if not dry:
        zamknij([akt])
    return [akt]


def zakoncz_wszystkie(zostaw=(), dry=False):
    cel = [w for w in app_windows() if not chronione(w, zostaw)]
    if not dry:
        zamknij(cel)
    return cel


def discord_keys(names):
    """Skrot w oknie Discorda: na chwile przelacz na Discorda, wcisnij, wroc."""
    front = next((w for w in app_windows() if w["front"]), None)
    if not any(w["exe"] == "Discord" for w in app_windows()):
        raise ValueError("Discord nie jest uruchomiony")
    osa('tell application "Discord" to activate')
    import time
    time.sleep(0.2)
    press_keys(names)
    if front and front["exe"] != "Discord" and re.fullmatch(r"[A-Za-z0-9.\-]+", front["id"]):
        time.sleep(0.08)
        osa("on run argv\ntell application id (item 1 of argv) to activate\nend run", front["id"])
