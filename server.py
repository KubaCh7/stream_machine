"""
Stream deck z telefonu: serwer na Windowsie albo macOS.
Telefon laczy sie po kablu USB (adb reverse), wiec nic nie jest wystawione do sieci.
Uruchom: start.bat (Windows), start.command (macOS) albo: python server.py
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Jako Deck.exe (PyInstaller) pliki (config.json, web/) leza obok exe, a nie w folderze tymczasowym
FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
WEB = ROOT / "web"
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
if MAC:
    sys.path.insert(0, str(ROOT))
    import mac  # noqa: E402  (akcje na macOS)

# Bez tego przy pythonw.exe kazde wywolanie adb/cmd mignie czarnym oknem
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW

# Kody klawiszy Windows (Virtual-Key codes)
VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "printscreen": 0x2C, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})       # f1..f24
VK.update({chr(c).lower(): c for c in range(0x41, 0x5B)})  # a..z
VK.update({str(d): 0x30 + d for d in range(10)})            # 0..9

# Klawisze, ktore Windows traktuje jako "rozszerzone" (potrzebna flaga)
EXTENDED = {0x5B, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27,
            0xB3, 0xB0, 0xB1, 0xB2, 0xAF, 0xAE, 0xAD}


def load_config():
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


CONFIG_LOCK = threading.Lock()


def save_config(cfg):
    """Zapis atomowy: najpierw plik tymczasowy, potem podmiana (nie ma polowicznie zapisanego configu)."""
    tmp = CONFIG_PATH.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG_PATH)


def normalize_url(raw):
    """Dopisuje https:// gdy brak; przepuszcza tylko http/https (nic innego nie otworzymy z telefonu)."""
    from urllib.parse import urlparse
    url = (raw or "").strip()
    if not url:
        raise ValueError("Pusty adres")
    if "://" not in url:
        url = "https://" + url
    import re
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc or any(c in url for c in " \"<>\r\n\t"):
        raise ValueError("Nieprawidlowy adres")
    host = p.hostname or ""
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*|\[[0-9a-f:.]+\]", host):
        raise ValueError("Nieprawidlowy adres")
    try:
        p.port                                   # np. "javascript:alert(1)" -> port "alert(1)" -> blad
    except ValueError:
        raise ValueError("Nieprawidlowy adres")
    return url


def brave_path():
    """Sciezka do brave.exe z rejestru (App Paths)."""
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe") as k:
                p = winreg.QueryValue(k, None)
                if p and Path(p).is_file():
                    return p
        except OSError:
            pass
    return None


FAV_DIR = WEB / "favicons"
FAV_TYPES = {"image/png": "png", "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico", "image/svg+xml": "svg",
             "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
FAV_CTYPE = {"png": "image/png", "ico": "image/x-icon", "svg": "image/svg+xml", "jpg": "image/jpeg",
             "webp": "image/webp", "gif": "image/gif"}


def fetch_favicon(url):
    """Ikona strony pobrana z niej samej (bez uslug posrednich). Zwraca nazwe pliku w web/favicons albo None."""
    import hashlib
    import urllib.request
    from html.parser import HTMLParser
    from urllib.parse import urljoin, urlparse

    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}

    def get(u, limit):
        with urllib.request.urlopen(urllib.request.Request(u, headers=ua), timeout=6) as r:
            if urlparse(r.geturl()).scheme not in ("http", "https"):
                raise ValueError("zly adres")
            return r.read(limit), r.headers.get_content_type(), r.geturl()

    class Linki(HTMLParser):
        def __init__(self):
            super().__init__(); self.ikony = []
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            rel = (a.get("rel") or "").lower()
            if tag == "link" and "icon" in rel and a.get("href"):
                size = max([int(s.split("x")[0]) for s in (a.get("sizes") or "").lower().split() if "x" in s and s.split("x")[0].isdigit()] or [0])
                # SVG na koncu: czesto jest jednokolorowy (np. czarny) i znika na ciemnym przycisku
                prio = 3 if "apple-touch-icon" in rel else (0 if (a.get("type") == "image/svg+xml" or a["href"].endswith(".svg")) else 1)
                self.ikony.append((prio, size, a["href"]))

    kandydaci = []
    try:
        html, _, final = get(url, 400_000)                 # wystarczy poczatek strony (<head>)
        p = Linki(); p.feed(html.decode("utf-8", "replace"))
        kandydaci = [urljoin(final, h) for _, _, h in sorted(p.ikony, key=lambda x: (x[0], x[1]), reverse=True)]
        base = final
    except Exception:
        base = url
    kandydaci.append(urljoin(base, "/favicon.ico"))
    host = urlparse(url).hostname or "x"
    FAV_DIR.mkdir(exist_ok=True)
    for k in kandydaci[:6]:
        try:
            if urlparse(k).scheme not in ("http", "https"):
                continue
            data, ctype, _ = get(k, 300_001)
            if len(data) > 300_000 or len(data) < 50:
                continue
            ext = FAV_TYPES.get(ctype) or (k.rsplit(".", 1)[-1].lower() if k.rsplit(".", 1)[-1].lower() in FAV_CTYPE else None)
            if not ext:
                continue
            name = f"{hashlib.sha1(host.encode()).hexdigest()[:12]}.{ext}"
            (FAV_DIR / name).write_bytes(data)
            return name
        except Exception:
            continue
    return None


def ustaw_ikone_w_tle(i, url):
    """Po zapisie adresu: w tle pobierz ikone strony i wstaw do przycisku (jesli adres sie w miedzyczasie nie zmienil)."""
    def praca():
        name = fetch_favicon(url)
        if not name:
            return
        with CONFIG_LOCK:
            cfg = load_config()
            if i < len(cfg["buttons"]) and cfg["buttons"][i].get("url") == url:
                cfg["buttons"][i]["icon"] = "fav:" + name
                save_config(cfg)
        print(f"  ikona strony: {name}")
    threading.Thread(target=praca, daemon=True).start()


def open_url(btn):
    url = normalize_url(btn.get("url"))
    if MAC:
        return mac.open_url(url, btn.get("private", True))
    if not WIN:
        print("  [test] otwieram:", url)
        return
    brave = brave_path()
    if brave:
        args = [brave] + (["--incognito"] if btn.get("private", True) else []) + [url]
        subprocess.Popen(args, creationflags=NO_WINDOW)   # lista argumentow, bez powloki
    else:
        os.startfile(url)                                  # awaryjnie: domyslna przegladarka


def press_keys(names):
    """Wciska kombinacje (np. ctrl+shift+m) i puszcza w odwrotnej kolejnosci."""
    if MAC:
        return mac.press_keys(names)
    if not WIN:
        print("  [test] klawisze:", "+".join(names))
        return
    import ctypes
    user32 = ctypes.windll.user32
    codes = []
    for n in names:
        key = n.lower()
        if key not in VK:
            raise ValueError(f"Nieznany klawisz: {n}")
        codes.append(VK[key])
    # Kod skanowania (scan code) obok kodu wirtualnego: bez niego czesc programow
    # (np. globalne skroty Discorda) moze nie rozpoznac klawisza.
    scans = [user32.MapVirtualKeyW(c, 0) & 0xFF for c in codes]
    # Krotkie przerwy (8 ms): szybciej niz wczesniej (20 ms), a programy nadal widza kombinacje
    for c, s in zip(codes, scans):
        user32.keybd_event(c, s, 1 if c in EXTENDED else 0, 0)
        time.sleep(0.008)
    for c, s in zip(reversed(codes), reversed(scans)):
        user32.keybd_event(c, s, (1 if c in EXTENDED else 0) | 2, 0)
        time.sleep(0.008)


def find_discord_window():
    """Glowne okno Discorda (takze schowane w zasobniku). Zwraca (hwnd, czy_widoczne) albo (None, False)."""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    found = []

    exe_of = window_exe

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        # Okno Discorda: klasa Chromium, tytul konczy sie na "Discord" (np. "Znajomi - Discord")
        if cls.value == "Chrome_WidgetWin_1" and title.value.endswith("Discord") \
                and exe_of(hwnd).lower().endswith("\\discord.exe"):
            found.append((hwnd, bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(cb, 0)
    found.sort(key=lambda f: not f[1])  # widoczne najpierw
    return found[0] if found else (None, False)


def bring_to_front(hwnd):
    """SetForegroundWindow z obejsciem blokady Windows (krotkie wcisniecie Alt)."""
    import ctypes
    user32 = ctypes.windll.user32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)


def discord_keys(names):
    """Skrot Discorda dziala tylko w jego oknie: na chwile przelacz na Discorda, wcisnij, wroc."""
    if MAC:
        return mac.discord_keys(names)
    if not WIN:
        print("  [test] discord:", "+".join(names))
        return
    import ctypes
    user32 = ctypes.windll.user32
    hwnd, visible = find_discord_window()
    if not hwnd:
        raise ValueError("Discord nie jest uruchomiony")
    prev = user32.GetForegroundWindow()
    was_min = bool(user32.IsIconic(hwnd))
    if prev != hwnd:
        if not visible:
            user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE (byl schowany w zasobniku)
        bring_to_front(hwnd)
        time.sleep(0.15)
    press_keys(names)
    time.sleep(0.08)
    if prev and prev != hwnd:
        if not visible:
            user32.ShowWindow(hwnd, 0)  # SW_HIDE: z powrotem do zasobnika
        elif was_min:
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        bring_to_front(prev)


# ---------------- Zakoncz: zamykanie aplikacji ----------------
# Nigdy nie zamykamy tych procesow (powloka Windows, systemowe okna, ten serwer, adb).
CHRONIONE = {
    "explorer.exe", "dwm.exe", "csrss.exe", "winlogon.exe", "lockapp.exe", "logonui.exe", "sihost.exe",
    "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
    "textinputhost.exe", "ctfmon.exe", "securityhealthsystray.exe", "securityhealthhost.exe",
    "systemsettingsbroker.exe", "runtimebroker.exe", "widgets.exe", "widgetservice.exe", "phoneexperiencehost.exe",
    "python.exe", "pythonw.exe", "adb.exe", "conhost.exe", "openconsole.exe",
}
POWLOKA = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"}


def window_exe(hwnd):
    """Pelna sciezka exe procesu, do ktorego nalezy okno ('' gdy brak dostepu)."""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        kernel32.CloseHandle(h)


def app_windows():
    """Okna aplikacji jak na pasku zadan / Alt+Tab: widoczne, bez wlasciciela, nie narzedziowe, nie ukryte (cloaked)."""
    import ctypes
    from ctypes import wintypes
    user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        if not user32.IsWindowVisible(h) or user32.GetWindow(h, 4):          # GW_OWNER
            return True
        if user32.GetWindowLongW(h, -20) & 0x80:                              # WS_EX_TOOLWINDOW
            return True
        cloaked = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)            # DWMWA_CLOAKED
        if cloaked.value:
            return True
        title = ctypes.create_unicode_buffer(256); user32.GetWindowTextW(h, title, 256)
        cls = ctypes.create_unicode_buffer(128); user32.GetClassNameW(h, cls, 128)
        if not title.value or cls.value in POWLOKA:
            return True
        pid = wintypes.DWORD(); user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        out.append({"hwnd": h, "pid": pid.value, "exe": window_exe(h), "cls": cls.value, "title": title.value})
        return True

    user32.EnumWindows(cb, 0)
    return out


def chronione(w, zostaw=()):
    name = os.path.basename(w["exe"]).lower()
    if not name:
        return True                       # brak dostepu (np. program jako administrator) -> nie ruszamy
    if name == "explorer.exe":
        return w["cls"] != "CabinetWClass"  # okna folderow mozna zamknac, sama powloka nie
    return name in CHRONIONE or name in {z.lower() for z in zostaw}


def zamknij(okna):
    """Lagodne zamkniecie (WM_CLOSE, jak klikniecie X): aplikacja moze jeszcze zapytac o zapis."""
    import ctypes
    for w in okna:
        ctypes.windll.user32.PostMessageW(w["hwnd"], 0x0010, 0, 0)


def zakoncz_aktywna(zostaw=(), dry=False):
    """Zamyka aplikacje na wierzchu (wszystkie jej okna)."""
    if MAC:
        return mac.zakoncz_aktywna(zostaw, dry)
    import ctypes
    user32 = ctypes.windll.user32
    fg = user32.GetAncestor(user32.GetForegroundWindow(), 3)  # GA_ROOTOWNER
    okna = app_windows()
    akt = next((w for w in okna if w["hwnd"] == fg), None)
    if not akt or chronione(akt, zostaw):
        raise ValueError("Brak aktywnej aplikacji do zamkniecia")
    cel = [w for w in okna if w["pid"] == akt["pid"] and not chronione(w, zostaw)]
    if akt["cls"] == "CabinetWClass":
        cel = [akt]                       # folder: tylko to jedno okno
    if not dry:
        zamknij(cel)
    return cel


def zakoncz_wszystkie(zostaw=(), dry=False):
    if MAC:
        return mac.zakoncz_wszystkie(zostaw, dry)
    cel =[w for w in app_windows() if not chronione(w, zostaw)]
    if not dry:
        zamknij(cel)
    return cel


def run_button(btn):
    action = btn.get("action")
    if action == "endtask":
        cel = zakoncz_aktywna(load_config().get("zostaw", []))
        print("  zamykam:", ", ".join(sorted({os.path.basename(w['exe']) for w in cel})))
        return
    if action == "key":
        press_keys(btn["keys"])
    elif action == "discord":
        discord_keys(btn["keys"])
    elif action == "url":
        open_url(btn)
    elif action == "empty":
        raise ValueError("Pusty przycisk: przytrzymaj go na telefonie, zeby ustawic adres")
    elif action == "open":
        # target moze byc jednym napisem albo lista (otwiera kilka rzeczy naraz).
        # Na macOS najpierw "target_mac" (nazwa aplikacji, np. "Visual Studio Code"), jesli jest.
        target = btn.get("target_mac", btn["target"]) if MAC else btn["target"]
        targets = target if isinstance(target, list) else [target]
        for t in targets:
            if WIN:
                os.startfile(t)
            elif MAC:
                mac.open_target(t)
            else:
                print("  [test] otwieram:", t)
    elif action == "cmd":
        if WIN:
            subprocess.Popen(btn["command"], shell=True, creationflags=NO_WINDOW)
        elif MAC:
            subprocess.Popen(btn.get("command_mac", btn["command"]), shell=True)
        else:
            print("  [test] komenda:", btn["command"])
    else:
        raise ValueError(f"Nieznana akcja: {action}")


def system_muted():
    """Prawdziwy stan wyciszenia glosnikow Windowsa (Core Audio: IAudioEndpointVolume::GetMute)."""
    if MAC:
        return mac.system_muted()
    if not WIN:
        return False
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]

    def guid(s):
        g = GUID()
        ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
        return g

    def call(obj, index, *args, argtypes=()):
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])
        return fn(obj, *args)

    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    enum = ctypes.c_void_p(); dev = ctypes.c_void_p(); vol = ctypes.c_void_p()
    try:
        clsid = guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")       # MMDeviceEnumerator
        iid_enum = guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")    # IMMDeviceEnumerator
        iid_vol = guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")     # IAudioEndpointVolume
        ole32.CoCreateInstance(ctypes.byref(clsid), None, 23, ctypes.byref(iid_enum), ctypes.byref(enum))
        # GetDefaultAudioEndpoint(eRender=0, eMultimedia=1)
        call(enum, 4, 0, 1, ctypes.byref(dev), argtypes=(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)))
        # IMMDevice::Activate(iid, CLSCTX_ALL, NULL, &vol)
        call(dev, 3, ctypes.byref(iid_vol), 23, None, ctypes.byref(vol),
             argtypes=(ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
        muted = wintypes.BOOL()
        call(vol, 15, ctypes.byref(muted), argtypes=(ctypes.POINTER(wintypes.BOOL),))  # GetMute
        return bool(muted.value)
    except OSError:
        return False
    finally:
        for o in (vol, dev, enum):
            if o.value:
                call(o, 2)  # Release
        ole32.CoUninitialize()


# Stan Discorda nie da sie odczytac z zewnatrz, wiec serwer pamieta go po kliknieciach z decka.
# Jak w Discordzie: deafen wycisza tez mikrofon; klikniecie mikrofonu w czasie deafenu zdejmuje oba.
STATE = {"mic": False, "deaf": False}
STATE_LOCK = threading.Lock()


def toggle_state(name):
    with STATE_LOCK:
        if name == "mic":
            if STATE["deaf"]:
                STATE["deaf"] = False
                STATE["mic"] = False
            else:
                STATE["mic"] = not STATE["mic"]
        elif name == "deaf":
            STATE["deaf"] = not STATE["deaf"]


_MUTE_CACHE = [0.0, False]


def muted_cached(max_age=0.8):
    """Stan wyciszenia z Windows, ale nie czesciej niz co ~0.8 s (zapytanie COM nie jest darmowe)."""
    now = time.time()
    if now - _MUTE_CACHE[0] > max_age:
        _MUTE_CACHE[:] = [now, system_muted()]
    return _MUTE_CACHE[1]


def current_state(fresh=False):
    with STATE_LOCK:
        s = {"mic": STATE["mic"] or STATE["deaf"], "deaf": STATE["deaf"]}
    s["pcmute"] = system_muted() if fresh else muted_cached()
    return s


_VER_CACHE = [0.0, 0.0]


def web_version(max_age=1.5):
    """Najnowszy czas zmiany plikow strony (telefon po tym poznaje aktualizacje); liczone najwyzej co 1.5 s."""
    now = time.time()
    if now - _VER_CACHE[0] > max_age:
        _VER_CACHE[:] = [now, max(p.stat().st_mtime for p in WEB.rglob("*") if p.is_file())]
    return _VER_CACHE[1]


_FILE_CACHE = {}


def read_cached(path):
    """Plik z pamieci; czytany z dysku ponownie tylko gdy sie zmienil (czas/rozmiar)."""
    st = path.stat()
    key = (st.st_mtime_ns, st.st_size)
    hit = _FILE_CACHE.get(path)
    if hit and hit[0] == key:
        return hit[1]
    data = path.read_bytes()
    _FILE_CACHE[path] = (key, data)
    return data


LAST_SEEN = [0.0]   # kiedy telefon ostatnio sie odezwal


def adb_path():
    """adb z PATH, a jak go tam nie ma (np. start z Findera na Macu) - z typowych miejsc."""
    found = shutil.which("adb")
    if found:
        return found
    home = Path.home()
    for p in (Path("/opt/homebrew/bin/adb"), Path("/usr/local/bin/adb"),
              home / "Library/Android/sdk/platform-tools/adb",
              Path(os.environ.get("LOCALAPPDATA", home)) / "Android/Sdk/platform-tools/adb.exe"):
        if p.is_file():
            return str(p)
    return "adb"


def keep_adb_reverse(port):
    """Przekierowanie portu po kablu. adb uruchamiamy tylko gdy telefon sie nie odzywa
    (np. po przepieciu kabla) - gdy deck dziala, nie odpalamy co chwile adb.exe."""
    adb = adb_path()
    while True:
        if time.time() - LAST_SEEN[0] > 6:
            try:
                subprocess.run([adb, "reverse", f"tcp:{port}", f"tcp:{port}"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                               creationflags=NO_WINDOW)
            except (FileNotFoundError, subprocess.TimeoutExpired):
                pass
        time.sleep(3)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"   # keep-alive: telefon nie otwiera nowego polaczenia przy kazdym zapytaniu

    def log_message(self, *args):
        pass  # bez spamu w konsoli

    def send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        LAST_SEEN[0] = time.time()
        path = self.path.split("?")[0]
        if path == "/poll":
            # Jedno zapytanie co 2 s: stany + wersje plikow (zamiast /state i /version osobno)
            return self.send(200, json.dumps({"state": current_state(), "web": web_version(),
                                              "config": CONFIG_PATH.stat().st_mtime}))
        if path == "/version":
            return self.send(200, json.dumps({"web": web_version(), "config": CONFIG_PATH.stat().st_mtime}))
        if path == "/state":
            return self.send(200, json.dumps(current_state()))
        if path == "/config":
            cfg = load_config()  # czytane za kazdym razem: zmiany w config.json bez restartu
            public = {
                "columns_landscape": cfg.get("columns_landscape", 5),
                "columns_portrait": cfg.get("columns_portrait", 3),
                # Bialy blysk po kliknieciu / przy odciszaniu (ustawiane w oknie "Deck - ustawienia")
                "flash": cfg.get("flash", True), "flash_unmute": cfg.get("flash_unmute", True),
                "buttons": [{"label": b.get("label", ""), "icon": b.get("icon", ""),
                             "color": b.get("color", "#334155"), "group": b.get("group", ""),
                             "state": b.get("state", ""), "action": b.get("action", ""),
                             "double": bool(b.get("double", False)),
                             "repeat": bool(b.get("repeat", False)),   # przytrzymanie powtarza (np. glosnosc)
                             # adres tylko dla przyciskow "url" (do edycji na telefonie)
                             **({"url": b.get("url", ""), "private": b.get("private", True)}
                                if b.get("action") in ("url", "empty") else {})}
                            for b in cfg["buttons"]],
            }
            return self.send(200, json.dumps(public, ensure_ascii=False))

        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/manifest.json": ("manifest.json", "application/manifest+json"),
            "/sw.js": ("sw.js", "text/javascript"),
            "/icon.svg": ("icon.svg", "image/svg+xml"),
        }
        if path in files:
            name, ctype = files[path]
            return self.send(200, read_cached(WEB / name), ctype)
        # Ikony aplikacji: /icons/<nazwa>.png (tylko litery/cyfry/-/_, bez wychodzenia z folderu)
        if path.startswith("/icons/") and path.endswith(".png"):
            name = path[len("/icons/"):-len(".png")]
            icon = WEB / "icons" / f"{name}.png"
            if name.replace("-", "").replace("_", "").isalnum() and icon.is_file():
                return self.send(200, read_cached(icon), "image/png", cache="max-age=86400")
        # Ikony stron: /favicons/<nazwa>.<png|ico|svg|jpg|webp|gif>
        if path.startswith("/favicons/") and "." in path:
            name, ext = path[len("/favicons/"):].rsplit(".", 1)
            fav = FAV_DIR / f"{name}.{ext}"
            if name.isalnum() and ext in FAV_CTYPE and fav.is_file():
                # SVG ze strony: blokada skryptow (i tak uzywamy go tylko w <img>)
                self.send_response(200)
                data = read_cached(fav)
                self.send_header("Content-Type", FAV_CTYPE[ext])
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                return self.wfile.write(data)
        # Czcionki: /fonts/<nazwa>.woff2
        if path.startswith("/fonts/") and path.endswith(".woff2"):
            name = path[len("/fonts/"):-len(".woff2")]
            font = WEB / "fonts" / f"{name}.woff2"
            if name.replace("-", "").replace("_", "").isalnum() and font.is_file():
                return self.send(200, read_cached(font), "font/woff2", cache="max-age=604800")
        self.send(404, '{"error":"not found"}')

    def do_POST(self):
        LAST_SEEN[0] = time.time()
        # Tresc zapytania czytamy zawsze do konca (przy keep-alive inaczej rozjechalyby sie kolejne zapytania)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 4096:
            self.close_connection = True
            return self.send(413, '{"error":"za duzo danych"}')
        raw = self.rfile.read(n) if n else b""
        parts = self.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "press" and parts[1].isdigit():
            buttons = load_config()["buttons"]
            i = int(parts[1])
            if i >= len(buttons):
                return self.send(404, '{"error":"no button"}')
            try:
                print(f"> {buttons[i].get('label', i)}")
                run_button(buttons[i])
                if buttons[i].get("state") in STATE:
                    toggle_state(buttons[i]["state"])
                elif buttons[i].get("state") == "pcmute":
                    time.sleep(0.12)  # Windows potrzebuje chwili na przelaczenie wyciszenia
                return self.send(200, json.dumps({"ok": True, "state": current_state(fresh=True)}))
            except Exception as e:
                print("  BLAD:", e)
                return self.send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
        # Przytrzymanie "Zakoncz" przez 5 s: zamknij wszystkie aplikacje (bez systemowych)
        if len(parts) == 2 and parts[0] == "hold" and parts[1].isdigit():
            cfg = load_config()
            i = int(parts[1])
            if i >= len(cfg["buttons"]) or cfg["buttons"][i].get("action") != "endtask":
                return self.send(404, '{"error":"no button"}')
            cel = zakoncz_wszystkie(cfg.get("zostaw", []))
            nazwy = sorted({os.path.basename(w["exe"]) for w in cel})
            print(f"> Zakoncz wszystkie: {', '.join(nazwy) or '(nic)'}")
            return self.send(200, json.dumps({"ok": True, "closed": nazwy}, ensure_ascii=False))
        # Edycja wlasnego przycisku z telefonu: POST /button/<i>  {"url","label","private"} albo {"clear": true}
        if len(parts) == 2 and parts[0] == "button" and parts[1].isdigit():
            try:
                body = json.loads(raw or b"{}")
                with CONFIG_LOCK:
                    cfg = load_config()
                    i = int(parts[1])
                    if i >= len(cfg["buttons"]) or cfg["buttons"][i].get("action") not in ("url", "empty"):
                        return self.send(403, '{"error":"tego przycisku nie mozna edytowac"}')
                    old = cfg["buttons"][i]
                    if body.get("clear"):
                        new = {"group": old.get("group", ""), "label": "Pusty", "icon": "plus", "color": "#64748b", "action": "empty"}
                    else:
                        url = normalize_url(body.get("url"))
                        from urllib.parse import urlparse
                        label = (str(body.get("label") or "").strip() or urlparse(url).netloc.removeprefix("www."))[:24]
                        new = {"group": old.get("group", ""), "label": label, "icon": "globe", "color": "#fb542b",
                               "action": "url", "url": url, "private": bool(body.get("private", True))}
                    cfg["buttons"][i] = new
                    save_config(cfg)
                print(f"> edycja przycisku #{i}: {new.get('label')} {new.get('url', '')}")
                if new.get("url"):
                    ustaw_ikone_w_tle(i, new["url"])
                return self.send(200, json.dumps({"ok": True}))
            except (ValueError, json.JSONDecodeError) as e:
                return self.send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
        # Przytrzymanie przycisku: popraw wskaznik (mic/deaf) bez wysylania klawisza
        if len(parts) == 3 and parts[0] == "state" and parts[2] == "toggle" and parts[1] in STATE:
            toggle_state(parts[1])
            return self.send(200, json.dumps({"ok": True, "state": current_state()}))
        self.send(404, '{"error":"not found"}')


def main():
    port = load_config().get("port", 8080)
    # Na Windowsie domyslne SO_REUSEADDR pozwala odpalic dwa serwery na tym samym porcie.
    # Wylaczone: drugi start (np. autostart + start.bat) po prostu sie zakonczy.
    # (Na macOS SO_REUSEADDR nie pozwala na dwa serwery, a bez niego restart czekalby na port.)
    ThreadingHTTPServer.allow_reuse_address = not WIN
    ThreadingHTTPServer.daemon_threads = True   # polaczenia keep-alive nie blokuja zamkniecia serwera
    threading.Thread(target=keep_adb_reverse, args=(port,), daemon=True).start()
    # Tylko localhost: telefon wchodzi przez kabel, z sieci nikt sie nie podlaczy
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError:
        # Port zajety: deck juz dziala (np. drugi dwuklik w Deck.exe). Bez okna bledu, tylko komunikat.
        msg = f"Stream deck juz dziala (port {port})."
        if FROZEN and WIN:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg, "Stream deck", 0x40)
        else:
            print(msg)
        return
    print(f"Stream deck dziala. Na telefonie otworz: http://localhost:{port}")
    print("Zamknij to okno, zeby wylaczyc.\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
