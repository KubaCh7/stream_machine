"""
Stream deck z telefonu: serwer na Windowsie albo macOS.
Telefon laczy sie po kablu USB (adb reverse), wiec nic nie jest wystawione do sieci.
Uruchom: start.bat (Windows), start.command (macOS) albo: python server.py
"""
import html
import ipaddress
import json
import socket
import re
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

    def publiczny(u):
        # Nie pobieramy z sieci domowej/komputera (router, 127.0.0.1...): tylko adresy z internetu
        h = urlparse(u).hostname
        if not h:
            return False
        try:
            adresy = {ai[4][0] for ai in socket.getaddrinfo(h, None)}
        except OSError:
            return False
        return all(ipaddress.ip_address(a.split("%")[0]).is_global for a in adresy)

    class BezPrywatnych(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if urlparse(newurl).scheme not in ("http", "https") or not publiczny(newurl):
                raise ValueError("zly adres")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    otwieracz = urllib.request.build_opener(BezPrywatnych)

    def get(u, limit):
        if not publiczny(u):
            raise ValueError("zly adres")
        with otwieracz.open(urllib.request.Request(u, headers=ua), timeout=6) as r:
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
    host = urlparse(url).hostname or "x"
    # Uslugi Google (classroom.google.com, drive.google.com...) bez logowania przekierowuja na strone logowania,
    # wiec ich prawdziwa ikona bierze sie z oficjalnych ikon produktow Google
    if host.endswith(".google.com") and host.count(".") == 2:
        prod = {"mail": "gmail", "docs": "docs", "sheets": "sheets", "slides": "slides"}.get(host.split(".")[0], host.split(".")[0])
        kandydaci += [f"https://www.gstatic.com/images/branding/product/2x/{prod}_2020q4_96dp.png",
                      f"https://www.gstatic.com/images/branding/product/2x/{prod}_96dp.png"]
    try:
        html, _, final = get(url, 400_000)                 # wystarczy poczatek strony (<head>)
        # Przekierowanie na inna strone (np. logowanie): jej ikona nie jest ikona tej strony
        if (urlparse(final).hostname or "") == host or (urlparse(final).hostname or "").endswith("." + host):
            p = Linki(); p.feed(html.decode("utf-8", "replace"))
            kandydaci += [urljoin(final, h) for _, _, h in sorted(p.ikony, key=lambda x: (x[0], x[1]), reverse=True)]
    except Exception:
        pass
    kandydaci.append(urljoin(url, "/favicon.ico"))
    FAV_DIR.mkdir(exist_ok=True)
    for k in kandydaci[:8]:
        try:
            if urlparse(k).scheme not in ("http", "https"):
                continue
            data, ctype, gdzie = get(k, 300_001)
            if "accounts.google.com" in gdzie or "/ServiceLogin" in gdzie:
                continue                                     # wyladowalismy na logowaniu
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


# ---------------- Gesty: MediaPipe Hand Landmarker (sciagany przy pierwszym wlaczeniu gestow) ----------------
# Stale wersje i sumy SHA-256: pobieramy tylko dokladnie te pliki (ok. 23 MB razem), zapis w folderze mediapipe/
MP_DIR = ROOT / "mediapipe"
_MP_NPM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.3.0/"
MP_PLIKI = {
    "vision_bundle.mjs": (_MP_NPM + "vision_bundle.mjs", "3fafd86d571630b39ca04db9b4c86e78b08cee5aade8896f67e6adc806c058f6"),
    "vision_wasm_internal.js": (_MP_NPM + "wasm/vision_wasm_internal.js", "63ccda62678e13d5070d638e067406717c299a6e72936979d7c6efc4ae9c272d"),
    "vision_wasm_internal.wasm": (_MP_NPM + "wasm/vision_wasm_internal.wasm", "c17c385bfc0000852dacf350f92c19a0e4bc353c2e17d96a866259bc9f68fe8e"),
    "hand_landmarker.task": ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
                             "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"),
}
MP_TYPY = {".mjs": "text/javascript", ".js": "text/javascript", ".wasm": "application/wasm", ".task": "application/octet-stream"}
_MP_LOCK = threading.Lock()


def mediapipe_plik(nazwa):
    """Sciezka do pliku MediaPipe (pobiera go, jesli jeszcze go nie ma). None = nieznany plik albo blad pobierania."""
    import hashlib
    import urllib.request
    if nazwa not in MP_PLIKI:
        return None
    url, sha = MP_PLIKI[nazwa]
    cel = MP_DIR / nazwa
    with _MP_LOCK:
        if cel.exists():
            return cel
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Deck/1.0 (stream deck)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read(40_000_000)
        except Exception as e:
            log(f"MediaPipe: nie pobrano {nazwa}: {e}")
            return None
        if hashlib.sha256(data).hexdigest() != sha:
            log(f"MediaPipe: zla suma kontrolna {nazwa}")
            return None
        MP_DIR.mkdir(exist_ok=True)
        tmp = cel.with_suffix(cel.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(cel)
        return cel


def log(msg):
    print("  " + str(msg))


# ---------------- Gesty liczone na komputerze ----------------
# Slaby telefon (np. Redmi 9C) liczy model dloni ~6 razy/s. Telefon moze wysylac male klatki JPEG przez kabel,
# a komputer liczy je tym samym modelem (pakiet "mediapipe" dla Pythona) w ~10 ms -> ~30 klatek/s.
_GPC = {"lm": None, "state": "", "msg": "", "ts": 0}
_GPC_LOCK = threading.Lock()


def _gpc_instaluj():
    _GPC.update(state="installing", msg="Instaluję pakiet mediapipe na komputerze (ok. 100 MB, kilka minut)…")
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "mediapipe"],
                           capture_output=True, text=True, timeout=1800, creationflags=NO_WINDOW)
        if r.returncode != 0:
            ost = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["?"]
            _GPC.update(state="error", msg="Nie zainstalowano mediapipe: " + ost[0][:200])
            return
        _GPC.update(state="", msg="")
    except Exception as e:
        _GPC.update(state="error", msg=f"Nie zainstalowano mediapipe: {e}")


_GPC_INIT = threading.Lock()


def gesty_pc_model(instaluj=False):
    """HandLandmarker na komputerze albo None (stan i opis w _GPC)."""
    if _GPC["lm"]:
        return _GPC["lm"]
    with _GPC_INIT:   # kilka klatek naraz nie tworzy kilku modeli
        return _gesty_pc_model(instaluj)


def _gesty_pc_model(instaluj):
    if _GPC["lm"]:
        return _GPC["lm"]
    if FROZEN:
        _GPC.update(state="error", msg="Deck.exe tego nie umie: uruchom deck z Pythona (start.bat).")
        return None
    if _GPC["state"] == "installing":
        return None
    try:
        import mediapipe  # noqa: F401
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions
    except Exception:
        if instaluj:
            threading.Thread(target=_gpc_instaluj, daemon=True).start()
            _GPC["state"] = "installing"
        else:
            _GPC.update(state="missing", msg="Na komputerze brakuje pakietu mediapipe (deck zainstaluje go sam).")
        return None
    plik = mediapipe_plik("hand_landmarker.task")
    if not plik:
        _GPC.update(state="error", msg="Nie pobrano modelu dłoni (komputer potrzebuje internetu).")
        return None
    try:
        opt = vision.HandLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(plik)),
                                           running_mode=vision.RunningMode.VIDEO, num_hands=1,
                                           min_hand_detection_confidence=0.3, min_hand_presence_confidence=0.3,
                                           min_tracking_confidence=0.3)   # nizej = nie gubi rozmazanej dloni w szybkim ruchu
        _GPC["lm"] = vision.HandLandmarker.create_from_options(opt)
        _GPC.update(state="ready", msg="")
    except Exception as e:
        _GPC.update(state="error", msg=f"Model dłoni na komputerze nie ruszył: {e}"[:300])
    return _GPC["lm"]


class _Clahe:
    """CLAHE z OpenCV tworzony przy pierwszym uzyciu (cv2 ladujemy dopiero przy gestach)."""
    c = None

    def apply(self, img):
        import cv2
        if self.c is None:
            self.c = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4))
        return self.c.apply(img)


_GPC_CLAHE = _Clahe()


def gesty_pc_klatka(jpg):
    """JPEG z telefonu -> 21 punktow dloni [[x, y, z], ...] (0-1) albo None."""
    import numpy as np
    import cv2
    import mediapipe as mp
    lm = gesty_pc_model()
    if not lm:
        raise RuntimeError(_GPC["msg"] or "model niegotowy")
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("zla klatka")
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    with _GPC_LOCK:
        ts = max(int(time.monotonic() * 1000), _GPC["ts"] + 1)   # czas klatek musi rosnac
        _GPC["ts"] = ts
        r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
        if not r.hand_landmarks:
            # dlon zlewa sie z tlem (sciana w kolorze skory, slabe swiatlo): druga proba z podbitym kontrastem lokalnym
            lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
            lab[:, :, 0] = _GPC_CLAHE.apply(lab[:, :, 0])
            ts += 1
            _GPC["ts"] = ts
            r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)), ts)
    if not r.hand_landmarks:
        return None
    return [[round(p.x, 4), round(p.y, 4), round(p.z, 4)] for p in r.hand_landmarks[0]]


# ---------------- Aplikacje z komputera (dodawane z telefonu) ----------------
APPS_CACHE = {"t": 0.0, "list": []}
APPS_LOCK = threading.Lock()


def lista_apek(fresh=False):
    """Lista aplikacji z komputera (menu Start / Programy), trzymana 2 min, zeby telefon nie czekal za kazdym razem."""
    import apki
    with APPS_LOCK:
        if fresh or time.time() - APPS_CACHE["t"] > 120 or not APPS_CACHE["list"]:
            APPS_CACHE["list"] = apki.lista()
            APPS_CACHE["t"] = time.time()
        return APPS_CACHE["list"]


def edytowalny(b):
    """Z telefonu mozna zmieniac: puste miejsca, strony i aplikacje dodane z listy (z telefonu albo z okna ustawien)."""
    return b.get("action") in ("url", "empty") or (b.get("action") == "open" and b.get("mine"))


def dopilnuj_pustego(cfg, group):
    """Po zajeciu pustego miejsca: dodaj nowe puste na koncu tej grupy, zeby z telefonu zawsze dalo sie dodac kolejny."""
    btns = cfg["buttons"]
    if any(b.get("group") == group and b.get("action") == "empty" for b in btns):
        return
    last = max((k for k, b in enumerate(btns) if b.get("group") == group), default=len(btns) - 1)
    btns.insert(last + 1, {"group": group, "label": "Pusty", "icon": "plus", "color": "#64748b", "action": "empty"})


def ustaw_ikone_apki_w_tle(app_id, name):
    """Ikona apki trwa ok. 2 s (PowerShell), wiec w tle; potem podmienia litere na prawdziwa ikone."""
    def praca():
        import apki
        n = apki.ikona(app_id, name, WEB / "icons")
        if not n:
            return
        cel = apki.cel(app_id)["target"]
        with CONFIG_LOCK:
            cfg = load_config()
            zmiana = False
            for b in cfg["buttons"]:
                if b.get("action") == "open" and b.get("mine") and b.get("target") == cel and b.get("icon") != f"app:{n}":
                    b["icon"] = f"app:{n}"; zmiana = True
            if zmiana:
                save_config(cfg)
        print(f"  ikona apki: {n}")
    threading.Thread(target=praca, daemon=True).start()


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


# Na Macu przycisk Brave pokazuje i otwiera Safari (strony tez ida do Safari, patrz mac.open_url)
SAFARI_IKONA = ["globe"]


def ikona_safari():
    """Prawdziwa ikona Safari z systemu (sips) -> web/icons/safari.png; bez niej zostaje globus."""
    import apki
    for app in ("/Applications/Safari.app", "/System/Volumes/Preboot/Cryptexes/App/System/Applications/Safari.app"):
        if os.path.isdir(app) and apki.ikona(app, "Safari", WEB / "icons"):
            SAFARI_IKONA[0] = "app:safari"
            return


def mac_przegladarka(b):
    if not MAC or b.get("action") != "open":
        return b
    t = b.get("target_mac", b.get("target"))
    if not (isinstance(t, str) and t.strip().lower() in ("brave", "brave browser")):
        return b
    label = "Safari" if str(b.get("label", "")).strip().lower() in ("brave", "brave browser", "") else b["label"]
    return dict(b, target_mac="Safari", label=label, icon=SAFARI_IKONA[0])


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


_KOLEJKA = None


def _w_tle(fn):
    """Akcja w osobnym watku, po kolei (kolejnosc klikniec sie nie miesza)."""
    global _KOLEJKA
    import queue
    if _KOLEJKA is None:
        _KOLEJKA = queue.Queue()

        def robotnik():
            if WIN:
                try:
                    import ctypes
                    ctypes.windll.ole32.CoInitialize(None)   # os.startfile / skroty potrzebuja COM w tym watku
                except Exception:
                    pass
            while True:
                f = _KOLEJKA.get()
                try:
                    f()
                except Exception as e:
                    print("  BLAD:", e)
        threading.Thread(target=robotnik, daemon=True).start()
    _KOLEJKA.put(fn)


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
        target = mac_przegladarka(btn).get("target_mac", btn["target"]) if MAC else btn["target"]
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


def audio(level=None):
    """Glosnosc i wyciszenie glosnikow Windowsa (Core Audio: IAudioEndpointVolume).
    Bez argumentu: zwraca {"level": 0-100, "muted": bool}. Z level (0-100): ustawia glosnosc i zwraca nowy stan."""
    if MAC:
        return mac.audio(level)
    if not WIN:
        return {"level": 0, "muted": False}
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
        if level is not None:
            # SetMasterVolumeLevelScalar(float, eventContext)
            call(vol, 7, ctypes.c_float(max(0.0, min(100.0, float(level))) / 100), None, argtypes=(ctypes.c_float, ctypes.c_void_p))
        muted = wintypes.BOOL(); scalar = ctypes.c_float()
        call(vol, 15, ctypes.byref(muted), argtypes=(ctypes.POINTER(wintypes.BOOL),))        # GetMute
        call(vol, 9, ctypes.byref(scalar), argtypes=(ctypes.POINTER(ctypes.c_float),))       # GetMasterVolumeLevelScalar
        return {"level": round(scalar.value * 100), "muted": bool(muted.value)}
    except OSError:
        return {"level": 0, "muted": False}
    finally:
        for o in (vol, dev, enum):
            if o.value:
                call(o, 2)   # Release
        ole32.CoUninitialize()


def spotify_mac(level=None, step=None):
    """Glosnosc samego Spotify na Macu (AppleScript); None, gdy Spotify nie jest wlaczony."""
    import muzyka
    if not muzyka.TerazGraMac.dziala():
        return None          # Spotify wylaczony (bez pytania "Gdzie jest Spotify?")
    skrypt = 'if application "Spotify" is running then tell application "Spotify" to get sound volume'
    if level is not None or step is not None:
        cel = "(sound volume + (%d))" % int(step) if step is not None else str(int(max(0, min(100, float(level)))))
        skrypt = ('if application "Spotify" is running then tell application "Spotify"\n'
                  'set sound volume to %s\nget sound volume\nend tell' % cel)
    try:
        r = subprocess.run(["osascript", "-e", skrypt], capture_output=True, text=True, timeout=3)
        return int(r.stdout.strip()) if r.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def suwak_glosnosci(level=None, step=None, target=None):
    """Glosnosc pod suwakiem na decku: calego komputera albo tylko Spotify (ustawienie "volume_target").
    Zwraca {"level": 0-100 albo None (Spotify nie gra), "target": "system"|"spotify"}."""
    target = target or load_config().get("volume_target", "spotify")
    if target == "spotify":
        import spotify_api
        if spotify_api.connected():   # Premium + zalogowano: ten sam suwak co w aplikacji Spotify
            return {"level": spotify_api.glosnosc(level, step), "target": target}
    if target == "spotify" and MAC:
        return {"level": spotify_mac(level, step), "target": target}
    if target == "spotify":
        import glosnosc_apki
        r = glosnosc_apki.glosnosc("spotify.exe", level=level, step=step)
        return {"level": r["level"] if r else None, "target": target}
    if step is not None:
        level = audio()["level"] + step
    return {"level": audio(level)["level"], "target": "system"}


def system_muted():
    """Prawdziwy stan wyciszenia glosnikow (Windows / macOS)."""
    return audio()["muted"]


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
            if not STATE["deaf"]:
                STATE["mic"] = False      # wylaczenie deafenu odcisza tez mikrofon (nawet jesli byl wyciszony wczesniej)


# ---------------- Stan Claude Code (hooki w ~/.claude/settings.json wysylaja POST /claude?e=...) ----------------
# Kazda sesja osobno: {"state", "since", "msg", "proj", "t"}; na telefon idzie najwazniejszy stan.
CLAUDE = {}
CLAUDE_LOCK = threading.Lock()
CLAUDE_OSTATNI = [""]   # plik ostatniej rozmowy (podglad dziala tez, gdy pigulka juz zniknela)
CLAUDE_TTL = {"working": 20 * 60, "permission": 60 * 60, "stop": 30 * 60, "idle": 30 * 60}
CLAUDE_RANK = {"permission": 3, "working": 2, "stop": 1, "idle": 1}


def _z_hooka(raw, key):
    """Pole tekstowe z JSON-a hooka. Duze wyniki narzedzi bywaja ucinane, wiec gdy JSON sie nie da, szukamy po tekscie."""
    m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % key, raw)
    if not m:
        return ""
    try:
        return json.loads(f'"{m.group(1)}"')
    except ValueError:
        return m.group(1)


def claude_zdarzenie(e, raw, t=None):
    if e == "seen":
        claude_przeczytane()
        return
    if e not in ("working", "permission", "ask", "stop", "idle", "end"):
        return
    sid = _z_hooka(raw, "session_id")[:80] or "?"
    teraz = time.time()
    _AUTO["hook"] = teraz
    with CLAUDE_LOCK:
        s = CLAUDE.get(sid)
        if t and s and t < s.get("t", 0):
            return   # hooki leca w tle, wiec stare zdarzenie moze dojsc po nowszym
        if e == "end":
            CLAUDE.pop(sid, None)
            return
        msg = ""
        if e in ("permission", "ask"):
            msg = _z_hooka(raw, "message") or {"AskUserQuestion": "Claude zadaje pytanie",
                                                "ExitPlanMode": "Claude pokazuje plan"}.get(_z_hooka(raw, "tool_name"), "")
            e = "permission"
        if e == "idle" and s and s["state"] == "permission":
            return   # przypomnienie o bezczynnosci nie zaslania czekania na zatwierdzenie
        cwd = _z_hooka(raw, "cwd")
        tp = _z_hooka(raw, "transcript_path") or (s or {}).get("tp", "")
        if tp:
            CLAUDE_OSTATNI[0] = tp
        since = s["since"] if s and (s["state"] == e or (s["state"] == "permission" and e == "working")) else teraz
        CLAUDE[sid] = {"state": e, "since": since, "msg": msg[:160],
                       "proj": os.path.basename(cwd.rstrip("\\/")) if cwd else (s or {}).get("proj", ""),
                       "t": t or teraz, "seen": teraz, "tp": tp}


def _transkrypt(tp):
    """Plik rozmowy Claude Code (tylko .jsonl w ~/.claude). None, gdy sciezka jest podejrzana albo pliku nie ma."""
    try:
        p = Path(tp).resolve()
        baza = (Path.home() / ".claude").resolve()
        if p.suffix != ".jsonl" or baza not in p.parents or not p.is_file():
            return None
        return p
    except (OSError, ValueError):
        return None


def _opis_narzedzia(name, inp):
    inp = inp if isinstance(inp, dict) else {}
    for k in ("description", "command", "file_path", "pattern", "url", "prompt", "query"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            v = " ".join(v.split())
            return name + ": " + (v[:117] + "..." if len(v) > 120 else v)
    return name


# Zapas bez hookow (np. Claude Code w aplikacji desktopowej): najnowszy plik rozmowy w ~/.claude/projects.
# Plik rosnie = Claude pracuje; przestal rosnac = skonczyl (az do stukniecia albo przejscia do okna Claude).
_AUTO = {"scan": 0.0, "tp": "", "mtime": 0.0, "working": False, "stop_since": 0.0, "seen": 0.0, "hook": 0.0}


def _najnowsza_rozmowa():
    teraz = time.time()
    if teraz - _AUTO["scan"] < 3:
        return _AUTO["tp"], _AUTO["mtime"]
    _AUTO["scan"] = teraz
    best, bt = "", 0.0
    baza = Path.home() / ".claude" / "projects"
    try:
        for d in os.scandir(baza):
            if not d.is_dir():
                continue
            for f in os.scandir(d.path):
                if f.name.endswith(".jsonl"):
                    m = f.stat().st_mtime
                    if m > bt:
                        best, bt = f.path, m
    except OSError:
        pass
    _AUTO["tp"], _AUTO["mtime"] = best, bt
    return best, bt


def claude_auto_stan():
    """Stan Claude z samego pliku rozmowy, gdy zaden hook nie dal znac (apka desktopowa bez hookow)."""
    teraz = time.time()
    if teraz - _AUTO["hook"] < 30 * 60:
        return None                                     # hooki dzialaja, one sa dokladniejsze
    tp, mt = _najnowsza_rozmowa()
    if not tp:
        return None
    proj = Path(tp).parent.name.split("-")[-1] or "Claude"
    if teraz - mt < 12 and mt > _AUTO["seen"]:
        if not _AUTO["working"]:
            _AUTO["working"], _AUTO["since"] = True, mt
        _AUTO["stop_since"] = 0.0
        return {"state": "working", "for": int(teraz - _AUTO.get("since", mt)), "msg": "", "proj": proj, "n": 1}
    if _AUTO["working"]:
        _AUTO["working"], _AUTO["stop_since"] = False, mt
    if _AUTO["stop_since"] and _AUTO["seen"] < _AUTO["stop_since"] and teraz - _AUTO["stop_since"] < CLAUDE_TTL["stop"]:
        return {"state": "stop", "for": int(teraz - _AUTO["stop_since"]), "msg": "", "proj": proj, "n": 1}
    return None


def claude_widok():
    """Ostatnie wiadomosci rozmowy z Claude (do podgladu na telefonie): Ty, Claude i uzyte narzedzia."""
    with CLAUDE_LOCK:
        sesje = sorted(CLAUDE.values(), key=lambda x: (CLAUDE_RANK.get(x["state"], 0), x["since"]), reverse=True)
        top = sesje[0] if sesje else None
    tp = (top or {}).get("tp") or CLAUDE_OSTATNI[0]
    p = _transkrypt(tp) if tp else None
    nowy, nowy_t = _najnowsza_rozmowa()
    if nowy and (not p or (not top and nowy_t > p.stat().st_mtime)):
        p = _transkrypt(nowy) or p                      # bez hookow: ostatnio zmieniana rozmowa
    if not p:
        return {"items": [], "state": (top or {}).get("state"), "proj": (top or {}).get("proj", "")}
    st = p.stat()
    with open(p, "rb") as f:
        f.seek(max(0, st.st_size - 600_000))
        dane = f.read().decode("utf-8", "replace").splitlines()
    if st.st_size > 600_000:
        dane = dane[1:]                                  # pierwsza linijka urwana w polowie
    items = []
    for linia in dane:
        try:
            o = json.loads(linia)
        except ValueError:
            continue
        if not isinstance(o, dict) or o.get("isSidechain") or o.get("isMeta"):
            continue
        typ, m = o.get("type"), o.get("message") or {}
        tresc = m.get("content") if isinstance(m, dict) else None
        if typ == "user":
            teksty = [tresc] if isinstance(tresc, str) else [c.get("text", "") for c in tresc or [] if isinstance(c, dict) and c.get("type") == "text"]
            for t in teksty:
                t = (t or "").strip()
                if t and not t.startswith(("<command-", "<local-command", "<system-reminder", "Caveat:")):
                    items.append({"who": "user", "text": t[:4000]})
        elif typ == "assistant" and isinstance(tresc, list):
            for c in tresc:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "text" and (c.get("text") or "").strip():
                    items.append({"who": "claude", "text": c["text"].strip()[:8000]})
                elif c.get("type") == "tool_use":
                    opis = _opis_narzedzia(str(c.get("name", "")), c.get("input"))
                    if items and items[-1]["who"] == "tool" and len(items[-1]["text"].split("\n")) < 6:
                        items[-1]["text"] += "\n" + opis   # kilka narzedzi pod rzad w jednym dymku
                    else:
                        items.append({"who": "tool", "text": opis})
    return {"items": items[-40:], "state": (top or {}).get("state"), "proj": (top or {}).get("proj", "") or p.parent.name,
            "v": f"{st.st_mtime_ns}-{st.st_size}"}


def claude_przeczytane():
    """"Claude skonczyl" przeczytane (stukniecie na telefonie albo okno Claude na wierzchu): znika z decka."""
    _AUTO["seen"] = time.time()
    with CLAUDE_LOCK:
        for sid in [k for k, s in CLAUDE.items() if s["state"] in ("stop", "idle")]:
            del CLAUDE[sid]


def okno_claude_na_wierzchu():
    """Czy na komputerze aktywne jest okno Claude (aplikacja Claude albo terminal z Claude Code w tytule)."""
    if MAC:
        try:
            r = subprocess.run(["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true'],
                               capture_output=True, text=True, timeout=2)
            return r.stdout.strip().lower() == "claude"
        except (OSError, subprocess.TimeoutExpired):
            return False
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return False
    tytul = ctypes.create_unicode_buffer(256)
    u32.GetWindowTextW(hwnd, tytul, 256)
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = k32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf, n = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            exe = os.path.basename(buf.value).lower()
        k32.CloseHandle(h)
    return exe == "claude.exe" or "claude code" in tytul.value.lower()


def claude_stan():
    """Najwazniejszy stan ze wszystkich sesji: zatwierdzenie > praca > czekanie."""
    teraz = time.time()
    if any(s["state"] in ("stop", "idle") for s in list(CLAUDE.values())) or (_AUTO["stop_since"] and _AUTO["seen"] < _AUTO["stop_since"]):
        try:
            if okno_claude_na_wierzchu():
                claude_przeczytane()
        except Exception:
            pass
    with CLAUDE_LOCK:
        for sid in [k for k, s in CLAUDE.items() if teraz - s["seen"] > CLAUDE_TTL.get(s["state"], 1800)]:
            del CLAUDE[sid]
        if not CLAUDE:
            return claude_auto_stan()
        top = max(CLAUDE.values(), key=lambda s: (CLAUDE_RANK.get(s["state"], 0), s["since"]))
        return {"state": top["state"], "for": int(teraz - top["since"]), "msg": top["msg"], "proj": top["proj"],
                "n": sum(1 for s in CLAUDE.values() if s["state"] == top["state"])}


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
    """Przekierowanie portu po kablu, na KAZDYM podpietym telefonie (adb -s), bo samo "adb reverse"
    przy dwoch urzadzeniach konczy sie bledem "more than one device". adb uruchamiamy tylko, gdy telefon
    sie nie odzywa (np. po przepieciu kabla) - gdy deck dziala, nie odpalamy co chwile adb.exe."""
    adb = adb_path()
    puste, reset = 0, 0.0

    def run(*a):
        return subprocess.run([adb, *a], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)

    while True:
        if time.time() - LAST_SEEN[0] > 6:
            try:
                lista = run("devices").stdout.splitlines()[1:]
                telefony = [l.split()[0] for l in lista if l.strip().endswith("\tdevice") or l.split()[-1:] == ["device"]]
                for sn in telefony:
                    run("-s", sn, "reverse", f"tcp:{port}", f"tcp:{port}")
                puste = 0 if telefony else puste + 1
            except (FileNotFoundError, subprocess.TimeoutExpired, OSError, IndexError):
                puste += 1
            # Po starcie Windowsa adb bywa odpalony za wczesnie (zanim ruszy USB) i nie widzi telefonu:
            # gdy przez ~15 s nie ma ZADNEGO telefonu, restartujemy serwer adb (najwyzej raz na 2 minuty)
            if puste >= 5 and time.time() - reset > 120:
                reset, puste = time.time(), 0
                try:
                    run("kill-server")
                except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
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

    def host_ok(self):
        # Ochrona przed "DNS rebinding": ustawienia odpowiadaja tylko na wlasny adres
        return self.headers.get("Host") in (f"localhost:{PORT[0]}", f"127.0.0.1:{PORT[0]}")

    def cross_site(self):
        # Zadanie z innej strony (przegladarka na PC) albo "DNS rebinding": odrzucamy
        o = self.headers.get("Origin")
        return not self.host_ok() or (o is not None and o not in (f"http://localhost:{PORT[0]}", f"http://127.0.0.1:{PORT[0]}"))

    def do_GET(self):
        if self.cross_site():
            return self.send(403, "{}")
        LAST_SEEN[0] = time.time()
        path = self.path.split("?")[0]
        # Ustawienia na telefonie: to samo okno co na komputerze (ustawienia.html + panel.py)
        if path == "/ustawienia" or path.startswith("/api/"):
            if not self.host_ok():
                return self.send(403, "{}")
            if path == "/ustawienia":
                self.send_response(200)
                data = read_cached(ROOT / "ustawienia.html")
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                                 "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; font-src 'self'")
                self.end_headers()
                return self.wfile.write(data)
            if path == "/api/ping":
                return self.send(200, json.dumps({"config": panel.mtime()}))
            r = panel.get(path)
            if r:
                return self.send(r[0], json.dumps(r[1], ensure_ascii=False))
            return self.send(404, '{"error":"nie ma"}')
        if path in ("/spotify/login", "/spotify/callback"):
            # Logowanie do Spotify (Web API, glosnosc): tylko z wlasnego adresu, jak ustawienia
            if not self.host_ok():
                return self.send(403, "{}")
            import spotify_api
            from urllib.parse import parse_qs, urlsplit
            q = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            if path == "/spotify/login":
                cid = load_config().get("spotify_client_id", "")
                if not cid:
                    return self.send(400, "Najpierw wklej Client ID w ustawieniach (Muzyka i glosnosc).", "text/plain; charset=utf-8")
                self.send_response(302)
                self.send_header("Location", spotify_api.login_url(cid, PORT[0]))
                self.send_header("Content-Length", "0")
                return self.end_headers()
            err = q.get("error") or spotify_api.finish_login(q.get("state", ""), q.get("code", ""))
            msg = html.escape(f"Nie udalo sie: {err}") if err else "Polaczono ze Spotify. Mozesz zamknac te karte, suwak na decku steruje teraz glosnoscia Spotify."
            page = (f'<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    f'<body style="font:16px system-ui;padding:24px;background:#111;color:#eee">'
                    f'<p>{msg}</p><p><a style="color:#1ed760" href="/">Wroc do decka</a></p>')
            return self.send(200 if not err else 400, page, "text/html; charset=utf-8")
        if path == "/poll":
            # Jedno zapytanie co 2 s: stany + wersje plikow (zamiast /state i /version osobno)
            return self.send(200, json.dumps({"state": current_state(), "web": web_version(),
                                              "config": CONFIG_PATH.stat().st_mtime, "battery": baterie_z_nazwami(),
                                              "now": teraz_gra(), "music_on": muzyka_wlaczona(), "claude": claude_stan(),
                                              "volume": suwak_glosnosci()}, ensure_ascii=False))
        if path.startswith("/mp/"):
            # Model dloni do gestow (MediaPipe): pobierany raz na komputer, potem z dysku
            plik = mediapipe_plik(path[4:])
            if not plik:
                return self.send(404, "{}")
            data = plik.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MP_TYPY[plik.suffix])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "max-age=31536000, immutable")
            self.end_headers()
            return self.wfile.write(data)
        if path == "/claude/view":
            try:
                return self.send(200, json.dumps(claude_widok(), ensure_ascii=False))
            except Exception as e:
                return self.send(200, json.dumps({"items": [], "error": str(e)[:200]}))
        if path == "/lyrics":
            return self.send(200, json.dumps(tekst_piosenki(), ensure_ascii=False))
        if path == "/cover":
            # Okladka tego, co teraz gra (z sesji multimediow Windowsa)
            data = TERAZ.okladka if TERAZ else b""
            if not data:
                return self.send(404, '{"error":"brak okladki"}')
            ctype = "image/png" if data[:4] == bytes([0x89, 0x50, 0x4E, 0x47]) else "image/jpeg"
            return self.send(200, data, ctype, cache="max-age=3600")
        if path == "/version":
            return self.send(200, json.dumps({"web": web_version(), "config": CONFIG_PATH.stat().st_mtime}))
        if path == "/state":
            return self.send(200, json.dumps(current_state()))
        if path == "/apps":
            # Lista aplikacji do wyboru na telefonie (tylko nazwa i id z menu Start)
            try:
                return self.send(200, json.dumps({"apps": lista_apek("fresh" in self.path)}, ensure_ascii=False))
            except Exception as e:
                return self.send(500, json.dumps({"error": f"Nie udalo sie wczytac aplikacji: {e}"}, ensure_ascii=False))
        if path == "/config":
            cfg = load_config()  # czytane za kazdym razem: zmiany w config.json bez restartu
            public = {
                "columns_landscape": cfg.get("columns_landscape", 5),
                "columns_portrait": cfg.get("columns_portrait", 3),
                "app_rows": cfg.get("app_rows", 1),     # ile rzedow aplikacji widac od razu (0 = wszystkie)
                "ui_scale": cfg.get("ui_scale", 100),   # powiekszenie calego decka w % (male telefony)
                "lite": cfg.get("lite", "off"),         # tryb lekki (slabe telefony): on / off
                "gesture_sens": cfg.get("gesture_sens", "normal"),
                "gesture_fist": cfg.get("gesture_fist", ""), "gesture_fist_url": cfg.get("gesture_fist_url", ""),
                "gestures": cfg.get("gestures", False),  # gesty z przedniej kamery telefonu (domyslnie wylaczone)
                "vibrate": cfg.get("vibrate", True),     # wibracje telefonu po kliknieciu i gescie
                # Bialy blysk po kliknieciu / przy odciszaniu (ustawiane w oknie "Deck - ustawienia")
                "flash": cfg.get("flash", True), "flash_unmute": cfg.get("flash_unmute", True),
                "buttons": [{"label": b.get("label", ""), "icon": b.get("icon", ""),
                             "color": b.get("color", "#334155"), "group": b.get("group", ""),
                             "state": b.get("state", ""), "action": b.get("action", ""),
                             "double": bool(b.get("double", False)),
                             "repeat": bool(b.get("repeat", False)),   # przytrzymanie powtarza (np. glosnosc)
                             "mine": bool(b.get("mine")) and b.get("action") == "open",   # apka dodana z listy: edycja z telefonu
                             "keys": b.get("keys", []) if b.get("action") in ("key", "discord") else [],   # podpis pod przyciskiem (np. Win + D)
                             # adres tylko dla przyciskow "url" (do edycji na telefonie)
                             **({"url": b.get("url", ""), "private": b.get("private", True)}
                                if b.get("action") in ("url", "empty") else {})}
                            for b in map(mac_przegladarka, cfg["buttons"])],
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
        # Tresc zapytania czytamy zawsze do konca (przy keep-alive inaczej rozjechalyby sie kolejne zapytania)
        n = int(self.headers.get("Content-Length") or 0)
        if self.path.startswith("/claude?"):
            # Hook Claude Code z tego komputera. Wynik narzedzia bywa duzy: czytamy wszystko, trzymamy poczatek.
            # Naglowek X-Deck-Claude: strona z internetu nie wysle go bez zgody CORS.
            raw, zostalo = b"", n
            while zostalo > 0:
                kawalek = self.rfile.read(min(zostalo, 65536))
                if not kawalek:
                    break
                if len(raw) < 65536:
                    raw += kawalek
                zostalo -= len(kawalek)
            if self.headers.get("X-Deck-Claude") != "1" or self.cross_site():
                return self.send(403, "{}")
            from urllib.parse import parse_qs
            q = parse_qs(self.path.split("?", 1)[1])
            try:
                t = float(q.get("t", ["0"])[0]) / 1000 or None
            except ValueError:
                t = None
            claude_zdarzenie(q.get("e", [""])[0], raw[:65536].decode("utf-8", "replace"), t)
            return self.send(200, "{}")
        LAST_SEEN[0] = time.time()
        ustawienia = self.path.startswith("/api/")
        gest = self.path == "/gest/frame"
        rec = self.path == "/gest/rec"
        if n > (700_000 if ustawienia else 300_000 if gest else 4_000_000 if rec else 4096):          # ustawienia: obrazek ikony do ok. 500 KB
            self.close_connection = True
            return self.send(413, '{"error":"za duzo danych"}')
        raw = self.rfile.read(n) if n else b""
        # Kazdy POST tylko z decka: wlasny Host/Origin + naglowek X-Deck (strona z internetu nie wysle go bez zgody CORS)
        if self.cross_site() or self.headers.get("X-Deck") != "1":
            return self.send(403, '{"error":"brak dostepu"}')
        if gest:   # klatka z przedniej kamery telefonu -> punkty dloni policzone na komputerze
            try:
                return self.send(200, json.dumps({"lm": gesty_pc_klatka(raw)}))
            except Exception as e:
                return self.send(503, json.dumps({"error": str(e)[:300], "state": _GPC["state"]}, ensure_ascii=False))
        if rec:   # nagranie z "Dopasuj do mojej reki": zapis na komputerze (do sprawdzania gestow na prawdziwych ruchach)
            try:
                d = json.loads(raw)
                if not isinstance(d, dict) or not isinstance(d.get("steps"), list):
                    raise ValueError
                folder = ROOT / "gesty_nagrania"
                folder.mkdir(exist_ok=True)
                plik = folder / time.strftime("kalibracja-%Y%m%d-%H%M%S.json")
                plik.write_text(json.dumps(d), encoding="utf-8")
                stare = sorted(folder.glob("kalibracja-*.json"))[:-20]   # trzymamy 20 ostatnich
                for f in stare:
                    f.unlink()
                log(f"Gesty: zapisano nagranie {plik.name}")
                return self.send(200, json.dumps({"ok": True, "file": plik.name}))
            except (ValueError, OSError) as e:
                return self.send(400, json.dumps({"error": f"zle nagranie: {e}"[:200]}))
        if self.path == "/gest/fist":   # gest piesci: przycisk decka albo wlasny adres z ustawien (adres bierzemy z configu, nie od telefonu)
            cfg = load_config()
            cel = cfg.get("gesture_fist", "")
            try:
                if cel == "@url":
                    open_url({"url": cfg.get("gesture_fist_url", ""), "private": cfg.get("gesture_fist_private", True)})
                    return self.send(200, json.dumps({"ok": True, "name": cfg.get("gesture_fist_url", "")}, ensure_ascii=False))
                b = next((x for x in cfg["buttons"] if cel and x.get("label") == cel and x.get("action") in ("open", "url")), None)
                if not b:
                    return self.send(404, json.dumps({"error": "Pięść: wybierz apkę albo stronę w Ustawieniach"}, ensure_ascii=False))
                _w_tle(lambda: run_button(b)) if MAC else run_button(b)
                return self.send(200, json.dumps({"ok": True, "name": cel}, ensure_ascii=False))
            except Exception as e:
                return self.send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
        if self.path.split("?")[0] == "/gest/pc":   # stan liczenia na komputerze (?install=1: doinstaluj pakiet)
            ok = gesty_pc_model(instaluj="install=1" in self.path) is not None
            return self.send(200, json.dumps({"ok": ok, "state": _GPC["state"], "msg": _GPC["msg"]}, ensure_ascii=False))
        if ustawienia:
            # Tylko strona ustawien decka: wlasny Host + naglowek X-Deck (inna strona nie wysle go bez zgody CORS)
            if not self.host_ok() or self.headers.get("X-Deck") != "1":
                return self.send(403, '{"error":"brak dostepu"}')
            path = self.path.split("?")[0]
            if path == "/api/bye":
                return self.send(200, '{"ok":true}')
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self.send(400, '{"error":"Zle dane"}')
            r = panel.post(path, body)
            if r:
                return self.send(r[0], json.dumps(r[1], ensure_ascii=False))
            return self.send(404, '{"error":"nie ma"}')
        parts = self.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] == "press" and parts[1].isdigit():
            buttons = load_config()["buttons"]
            i = int(parts[1])
            if i >= len(buttons):
                return self.send(404, '{"error":"no button"}')
            try:
                print(f"> {buttons[i].get('label', i)}")
                with STATE_LOCK:
                    przed = dict(STATE)
                # Poprzedni / Play / Nastepny przy widzecie "tylko Spotify": sterujemy sesja Spotify (nie tym, co gra w przegladarce)
                b0 = buttons[i]
                if TERAZ and b0.get("action") == "key" and b0.get("keys") in (["play_pause"], ["next"], ["prev"])                         and (MAC or load_config().get("now_source", "spotify") == "spotify") and hasattr(TERAZ, "steruj"):
                    TERAZ.zrodlo = "spotify"
                    if MAC:
                        # AppleScript bywa wolny: odpowiadamy od razu, Spotify dostaje polecenie w tle
                        _w_tle(lambda: TERAZ.steruj(b0["keys"][0]) or run_button(b0))
                        return self.send(200, json.dumps({"ok": True, "state": current_state()}))
                    if TERAZ.steruj(b0["keys"][0]):
                        return self.send(200, json.dumps({"ok": True, "state": current_state(fresh=True)}))
                    import muzyka
                    if not muzyka.proces_dziala("spotify.exe"):
                        # Spotify zamkniety: nie wysylamy klawisza multimediow (Windows sterowalby przegladarka albo czyms innym)
                        return self.send(409, json.dumps({"ok": False, "error": "Spotify jest wyłączony"}))
                # Ciszej / Glosniej przy suwaku ustawionym na Spotify: zmieniaja glosnosc Spotify, nie calego komputera
                if buttons[i].get("action") == "key" and buttons[i].get("keys") in (["vol_up"], ["vol_down"])                         and load_config().get("volume_target") == "spotify":
                    suwak_glosnosci(step=5 if buttons[i]["keys"] == ["vol_up"] else -5)
                    return self.send(200, json.dumps({"ok": True, "state": current_state(fresh=True)}))
                if MAC and not buttons[i].get("state") and buttons[i].get("action") in ("key", "open", "url", "cmd", "discord"):
                    # Mac: zwykla akcja bez stanu w tle (AppleScript trwa). Windows robi ja od razu i zglasza blad telefonowi.
                    _w_tle(lambda: run_button(buttons[i]))
                    return self.send(200, json.dumps({"ok": True, "state": current_state()}))
                run_button(buttons[i])
                if buttons[i].get("state") in STATE:
                    toggle_state(buttons[i]["state"])
                # Wylaczenie deafenu przy osobno wyciszonym mikrofonie: Discord zostawilby mikrofon wyciszony,
                # wiec wciskamy tez skrot mikrofonu - odciszone jest i na decku, i w Discordzie
                if buttons[i].get("state") == "deaf" and przed["deaf"] and przed["mic"]:
                    mic = next((x for x in buttons if x.get("state") == "mic"), None)
                    if mic:
                        time.sleep(0.15)
                        run_button(mic)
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
                    if i >= len(cfg["buttons"]) or not edytowalny(cfg["buttons"][i]):
                        return self.send(403, '{"error":"tego przycisku nie mozna edytowac"}')
                    old = cfg["buttons"][i]
                    if body.get("clear"):
                        new = {"group": old.get("group", ""), "label": "Pusty", "icon": "plus", "color": "#64748b", "action": "empty"}
                    elif body.get("app"):
                        # Tylko apka z listy komputera - telefon nie moze wpisac wlasnej komendy ani sciezki
                        import apki
                        app = next((a for a in lista_apek() if a["id"] == body["app"]), None)
                        if not app:
                            raise ValueError("Nie ma takiej aplikacji na komputerze")
                        label = (str(body.get("label") or "").strip() or app["name"])[:24]
                        new = {"group": old.get("group", ""), "label": label, "icon": app["name"].strip()[:1].upper() or "?",
                               "color": "#64748b", "action": "open", **apki.cel(app["id"]), "mine": True}
                    else:
                        url = normalize_url(body.get("url"))
                        from urllib.parse import urlparse
                        label = (str(body.get("label") or "").strip() or urlparse(url).netloc.removeprefix("www."))[:24]
                        new = {"group": old.get("group", ""), "label": label, "icon": "globe", "color": "#fb542b",
                               "action": "url", "url": url, "private": bool(body.get("private", True))}
                    cfg["buttons"][i] = new
                    if old.get("action") == "empty" and new["action"] != "empty":
                        dopilnuj_pustego(cfg, new["group"])
                    save_config(cfg)
                print(f"> edycja przycisku #{i}: {new.get('label')} {new.get('url', '')}{new.get('target', '')}")
                if new.get("url"):
                    ustaw_ikone_w_tle(i, new["url"])
                if new.get("mine"):
                    ustaw_ikone_apki_w_tle(body["app"], app["name"])
                return self.send(200, json.dumps({"ok": True}))
            except (ValueError, json.JSONDecodeError) as e:
                return self.send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
        # Wlasna nazwa urzadzenia z bateria (przytrzymanie pierscienia na telefonie)
        if self.path.split("?")[0] == "/battery-name":
            try:
                b = json.loads(raw or b"{}")
                zmien_nazwe_baterii(b.get("orig"), b.get("name"))
            except (ValueError, TypeError, AttributeError) as e:
                return self.send(400, json.dumps({"error": str(e)}, ensure_ascii=False))
            return self.send(200, json.dumps({"ok": True, "battery": baterie_z_nazwami()}, ensure_ascii=False))
        # Suwak glosnosci: ustaw glosnosc glosnikow (0-100)
        if self.path.split("?")[0] == "/volume":
            try:
                level = float(json.loads(raw or b"{}").get("level"))
            except (ValueError, TypeError, AttributeError):
                return self.send(400, '{"error":"zla glosnosc"}')
            return self.send(200, json.dumps(suwak_glosnosci(level)))
        # Gesty z kamery: glosniej/ciszej o krok, w Spotify albo calego komputera (ustawienie "gesture_volume")
        if self.path.split("?")[0] == "/volume-step":
            try:
                step = max(-20, min(20, float(json.loads(raw or b"{}").get("step"))))
            except (ValueError, TypeError, AttributeError):
                return self.send(400, '{"error":"zly krok"}')
            cel = "system" if load_config().get("gesture_volume") == "system" else "spotify"
            return self.send(200, json.dumps(suwak_glosnosci(step=step, target=cel)))
        # Suwak "teraz gra": przewin utwor do podanej sekundy
        if self.path.split("?")[0] == "/seek":
            try:
                pos = float(json.loads(raw or b"{}").get("pos"))
            except (ValueError, TypeError, AttributeError):
                return self.send(400, '{"error":"zla pozycja"}')
            ok = TERAZ.przewin(pos) if TERAZ else False
            return self.send(200 if ok else 500, json.dumps({"ok": ok}))
        # Przytrzymanie przycisku: popraw wskaznik (mic/deaf) bez wysylania klawisza
        if len(parts) == 3 and parts[0] == "state" and parts[2] == "toggle" and parts[1] in STATE:
            toggle_state(parts[1])
            return self.send(200, json.dumps({"ok": True, "state": current_state()}))
        self.send(404, '{"error":"not found"}')


PORT = [8080]
panel = None


# ---------------- Teraz gra (tytul, okladka, przewijanie) ----------------
TERAZ = None

# ---------------- Baterie (sluchawki, myszka, klawiatura) ----------------
BATTERY = [[]]


_TEKSTY = {}   # (tytul, wykonawca) -> tekst z LRCLIB (zeby nie pytac w kolko)


def tekst_piosenki():
    """Tekst aktualnej piosenki z lrclib.net (darmowe, bez klucza). Synchronizowany, jesli jest:
    {"synced": [[sekunda, "linijka"], ...]} albo {"plain": "..."} albo {} (nie znaleziono)."""
    import urllib.parse
    import urllib.request
    n = teraz_gra()
    if not n or not n.get("title"):
        return {}
    key = (n.get("title"), n.get("artist"))
    if key in _TEKSTY:
        return _TEKSTY[key]

    def pobierz(url):
        req = urllib.request.Request(url, headers={"User-Agent": "Deck/1.0 (stream deck)"})
        with urllib.request.urlopen(req, timeout=6) as r:
            return json.loads(r.read())

    wynik = {}
    try:
        q = {"track_name": n["title"], "artist_name": n.get("artist") or ""}
        if n.get("dur"):
            q["duration"] = int(round(n["dur"]))
        try:
            d = pobierz("https://lrclib.net/api/get?" + urllib.parse.urlencode(q))
        except Exception:
            lst = pobierz("https://lrclib.net/api/search?" + urllib.parse.urlencode({"track_name": n["title"], "artist_name": n.get("artist") or ""}))
            d = next((x for x in lst if x.get("syncedLyrics")), lst[0] if lst else {})
        if d.get("syncedLyrics"):
            linie = []
            for line in d["syncedLyrics"].splitlines():
                m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)", line)
                if m:
                    linie.append([round(int(m.group(1)) * 60 + float(m.group(2)), 2), m.group(3).strip()])
            wynik = {"synced": linie}
        elif d.get("plainLyrics"):
            wynik = {"plain": d["plainLyrics"]}
        elif d.get("instrumental"):
            wynik = {"instrumental": True}
    except Exception:
        return {"error": True}        # bez cache: sprobuje znowu przy nastepnym otwarciu
    if len(_TEKSTY) > 30:
        _TEKSTY.clear()
    _TEKSTY[key] = wynik
    return wynik


def muzyka_wlaczona():
    """Czy gesty z kamery maja dzialac: przy widzecie "tylko Spotify" tylko wtedy, gdy Spotify jest wlaczony."""
    if load_config().get("now_source", "spotify") != "spotify":
        return True
    import muzyka
    if MAC:
        return muzyka.TerazGraMac.dziala()
    return muzyka.proces_dziala("spotify.exe")


def teraz_gra():
    """Widzet muzyki: tylko Spotify (domyslnie) albo wszystko, co gra (ustawienie "now_source")."""
    if not TERAZ:
        return None
    TERAZ.zrodlo = load_config().get("now_source", "spotify")
    if TERAZ.zrodlo == "spotify" and WIN:
        import muzyka
        if not muzyka.proces_dziala("spotify.exe"):
            TERAZ.ostatnio_uzyte = time.time()   # pomocnik dalej czeka, zeby widzet wrocil od razu po wlaczeniu Spotify
            return None                          # Spotify zamkniety: widzet znika od razu, bez starej sesji
    return TERAZ.teraz()


def baterie_z_nazwami():
    """Baterie z nazwami nadanymi przez uzytkownika (config.json: "battery_names": {nazwa z urzadzenia: wlasna})."""
    nazwy = load_config().get("battery_names") or {}
    return [dict(b, orig=b["name"], name=nazwy.get(b["name"]) or b["name"], custom=bool(nazwy.get(b["name"]))) for b in BATTERY[0]]


def zmien_nazwe_baterii(orig, nazwa):
    orig = str(orig or "").strip()[:60]
    nazwa = str(nazwa or "").strip()[:24]
    if not orig:
        raise ValueError("Brak urzadzenia")
    with CONFIG_LOCK:
        cfg = load_config()
        nazwy = dict(cfg.get("battery_names") or {})
        if nazwa and nazwa != orig:
            nazwy[orig] = nazwa
        else:
            nazwy.pop(orig, None)          # pusta nazwa = wroc do nazwy z urzadzenia
        cfg["battery_names"] = nazwy
        save_config(cfg)


def pilnuj_baterii():
    """Raz na minute, i tylko gdy telefon korzystal z decka w ostatnich 2 minutach (bez telefonu nic nie czyta)."""
    import baterie
    ostatnio = 0.0
    while True:
        teraz = time.time()
        if teraz - LAST_SEEN[0] < 120 and teraz - ostatnio >= 60:
            ostatnio = teraz
            try:
                BATTERY[0] = baterie.odczytaj()
            except Exception:
                pass
        time.sleep(5)


GIT_ENV = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")


def _git(*a, timeout=90):
    r = subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, timeout=timeout,
                       env=GIT_ENV, creationflags=NO_WINDOW)
    return r.stdout.strip() if r.returncode == 0 else None


def aktualizuj():
    """git pull (przycisk "Sprawdz aktualizacje" i raz dziennie). Zwraca {"ok", "msg"}."""
    if FROZEN:
        return {"ok": False, "msg": "Deck.exe nie aktualizuje sie sam. Uruchamiaj deck przez start.bat."}
    if not (ROOT / ".git").exists():
        return {"ok": False, "msg": "Ten folder nie jest z git clone, wiec nie ma skad pobrac zmian."}
    try:
        przed = _git("rev-parse", "HEAD")
        if _git("pull", "--ff-only", "--quiet") is None:
            return {"ok": False, "msg": "Nie udalo sie pobrac zmian (brak internetu albo lokalne zmiany w kodzie)."}
        po = _git("rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return {"ok": False, "msg": "Brak gita na komputerze."}
    if po == przed:
        return {"ok": True, "msg": "Masz najnowsza wersje."}
    return {"ok": True, "msg": "Zaktualizowano. Deck odswiezy sie za chwile."}


def _rewizja():
    """Aktualny commit odczytany z plikow .git (bez odpalania gita)."""
    try:
        head = (ROOT / ".git" / "HEAD").read_text().strip()
        if head.startswith("ref: "):
            ref = ROOT / ".git" / head[5:]
            if ref.exists():
                return ref.read_text().strip()
            for line in (ROOT / ".git" / "packed-refs").read_text().splitlines():
                if line.endswith(" " + head[5:]):
                    return line.split()[0]
        return head
    except OSError:
        return None


def auto_aktualizacja(server):
    """Raz po starcie i potem co 10 min git pull (wylaczenie: "auto_update": false w config.json).
    Strona i ustawienia odswiezaja sie same; po zmianie plikow .py serwer uruchamia sie od nowa."""
    if FROZEN or not (ROOT / ".git").exists():
        return
    start = _rewizja()
    nastepny = time.time() + 60
    while True:
        time.sleep(10)
        try:
            if time.time() >= nastepny:
                nastepny = time.time() + 600
                if load_config().get("auto_update", True):
                    aktualizuj()
            teraz = _rewizja()          # zmiana po pull (z tego watku albo z przycisku w ustawieniach)
            if teraz and start and teraz != start:
                zmiany = _git("diff", "--name-only", start, teraz) or ""
                start = teraz
                if any(f.endswith(".py") for f in zmiany.split()):
                    server.shutdown()          # zwalnia port dla nowego procesu
                    server.server_close()
                    subprocess.Popen([sys.executable, str(ROOT / "server.py")], cwd=str(ROOT), creationflags=NO_WINDOW)
                    os._exit(0)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass


def main():
    global panel, TERAZ
    port = load_config().get("port", 8080)
    PORT[0] = port
    import panel as _panel      # logika ustawien (ta sama co w oknie na komputerze)
    panel = _panel
    panel.deck = sys.modules[__name__]
    panel.TELEFON[0] = True
    # Na Windowsie domyslne SO_REUSEADDR pozwala odpalic dwa serwery na tym samym porcie.
    # Wylaczone: drugi start (np. autostart + start.bat) po prostu sie zakonczy.
    # (Na macOS SO_REUSEADDR nie pozwala na dwa serwery, a bez niego restart czekalby na port.)
    ThreadingHTTPServer.allow_reuse_address = not WIN
    ThreadingHTTPServer.daemon_threads = True   # polaczenia keep-alive nie blokuja zamkniecia serwera
    threading.Thread(target=keep_adb_reverse, args=(port,), daemon=True).start()
    threading.Thread(target=pilnuj_baterii, daemon=True).start()
    if MAC:
        threading.Thread(target=ikona_safari, daemon=True).start()
    import muzyka
    TERAZ = muzyka.nowa()   # PyWinRT (lekko), a bez niego PowerShell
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
    threading.Thread(target=auto_aktualizacja, args=(server,), daemon=True).start()
    print(f"Stream deck dziala. Na telefonie otworz: http://localhost:{port}")
    print("Zamknij to okno, zeby wylaczyc.\n")
    server.serve_forever()


if __name__ == "__main__":
    main()
