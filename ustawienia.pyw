"""
Deck - ustawienia: okno na komputerze do ukladania przyciskow decka.
Odpalasz kiedy chcesz (skrot "Deck - ustawienia" na pulpicie). Deck dziala bez niego.

- przeciaganie przyciskow (kolejnosc, przenoszenie miedzy grupami)
- ikony i kolory
- wlasne strony (adres, nazwa, okno prywatne, ikona strony)

Zmiany ida od razu do config.json; telefon sam je wczytuje (co 2 s sprawdza config).
Okno to Edge w trybie aplikacji. Zamkniecie okna = koniec programu.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as deck  # noqa: E402  (wspolne: odczyt/zapis configu, adresy, ikony stron)
ROOT = deck.ROOT       # folder decka (przy "Deck ustawienia.exe": folder obok exe)

PORT = 8091
HOST = "127.0.0.1"
UI = ROOT / "ustawienia.html"
WEB = deck.WEB
ICONS = WEB / "icons"
SYSTEM_ICONS = {"icon-192", "icon-512"}      # ikony samej apki decka, nie przyciskow

# ---------------------------------------------------------------- dane

def glyphs():
    """Ikony wbudowane (Phosphor) prosto z web/index.html, zeby byla jedna lista dla decka i ustawien."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    out = {}
    blok = re.search(r"const GLYPHS = \{(.*?)\n\};", html, re.S)
    if blok:
        out.update(dict(re.findall(r"^\s*(\w+):\s*'([^']*)'", blok.group(1), re.M)))
    out.update(dict(re.findall(r"^GLYPHS\.(\w+)\s*=\s*'([^']*)';", html, re.M)))
    return out


def app_icons():
    return sorted(p.stem for p in ICONS.glob("*.png") if p.stem not in SYSTEM_ICONS)


def fav_icons():
    deck.FAV_DIR.mkdir(exist_ok=True)
    return sorted((p.name for p in deck.FAV_DIR.iterdir() if p.is_file() and p.suffix[1:] in deck.FAV_CTYPE),
                  key=lambda n: -(deck.FAV_DIR / n).stat().st_mtime)


def mtime():
    # jako tekst: liczba nanosekund jest za duza dla JavaScriptu (zaokraglilby ja i zapis zawsze by sie "rozjechal")
    return str(deck.CONFIG_PATH.stat().st_mtime_ns)


# ---------------------------------------------------------------- walidacja

COLOR = re.compile(r"#[0-9a-fA-F]{6}")
GROUP = re.compile(r"[a-z0-9_-]{1,24}")


def ok_icon(icon, gl):
    """Ikona: nazwa wbudowanej, app:<plik w web/icons>, fav:<plik w web/favicons>, para app:, albo krotki tekst/emoji."""
    if isinstance(icon, list):
        return 1 <= len(icon) <= 2 and all(isinstance(i, str) and ok_icon(i, gl) and i.startswith("app:") for i in icon)
    if not isinstance(icon, str):
        return False
    if icon in gl:
        return True
    if icon.startswith("app:"):
        n = icon[4:]
        return n.replace("-", "").replace("_", "").isalnum() and (ICONS / f"{n}.png").is_file()
    if icon.startswith("fav:"):
        n = icon[4:]
        return "." in n and n.rsplit(".", 1)[0].isalnum() and n.rsplit(".", 1)[1] in deck.FAV_CTYPE \
            and (deck.FAV_DIR / n).is_file()
    return 0 < len(icon) <= 4 and "<" not in icon


def zbuduj(stare, items, gl):
    """Nowa lista przyciskow z tego, co przyslalo okno.
    Bezpieczenstwo: okno moze zmienic tylko wyglad (nazwa, ikona, kolor, grupa), kolejnosc i adresy wlasnych stron.
    Akcje (klawisze, programy, komendy) zawsze biora sie z config.json na dysku - nikt nie dopisze tu komendy."""
    if not isinstance(items, list) or len(items) > 80:
        raise ValueError("Zla lista przyciskow")
    out, uzyte = [], set()
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("Zly przycisk")
        ref = it.get("ref")
        if ref is None:
            b = {"action": "empty"}                               # nowy przycisk: tylko strona albo puste miejsce
        elif isinstance(ref, int) and 0 <= ref < len(stare) and ref not in uzyte:
            b = dict(stare[ref]); uzyte.add(ref)
        else:
            raise ValueError("Zly numer przycisku")
        label = str(it.get("label", "")).strip()[:28]
        if not label:
            raise ValueError("Przycisk musi miec nazwe")
        if not ok_icon(it.get("icon"), gl):
            raise ValueError(f"Nieznana ikona przy: {label}")
        if not COLOR.fullmatch(str(it.get("color", ""))):
            raise ValueError(f"Zly kolor przy: {label}")
        if not GROUP.fullmatch(str(it.get("group", ""))):
            raise ValueError(f"Zla grupa przy: {label}")
        b.update(label=label, icon=it["icon"], color=it["color"].lower(), group=it["group"])
        if b.get("action") in ("url", "empty"):
            url = str(it.get("url") or "").strip()
            if url:
                b["action"] = "url"; b["url"] = deck.normalize_url(url); b["private"] = bool(it.get("private", True))
            else:
                b["action"] = "empty"; b.pop("url", None); b.pop("private", None)
        if b.get("action") == "key":                               # przytrzymanie powtarza (glosnosc itp.)
            if it.get("repeat"):
                b["repeat"] = True
            else:
                b.pop("repeat", None)
        out.append(b)
    return out


# ---------------------------------------------------------------- serwer okna

LAST_PING = [time.time()]
# Cofnij: poprzednie listy przyciskow trzymane tutaj (z pelnymi akcjami), nie w oknie
HISTORIA = []
SEEN = [False]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", cache="no-store", extra=None):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def json(self, code, obj):
        return self.send(code, json.dumps(obj, ensure_ascii=False))

    def host_ok(self):
        # Ochrona przed "DNS rebinding": odpowiadamy tylko na wlasny adres
        return self.headers.get("Host") in (f"{HOST}:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.host_ok():
            return self.send(403, "{}")
        path = self.path.split("?")[0]
        if path == "/":
            return self.send(200, UI.read_bytes(), "text/html; charset=utf-8",
                             extra={"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; "
                                    "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; font-src 'self'"})
        if path == "/api/ping":
            LAST_PING[0] = time.time(); SEEN[0] = True
            return self.json(200, {"config": mtime()})
        if path == "/api/config":
            cfg = deck.load_config()
            return self.json(200, {"version": mtime(), "buttons": cfg["buttons"], "glyphs": glyphs(), "undo": len(HISTORIA),
                                   "options": {"flash": cfg.get("flash", True), "flash_unmute": cfg.get("flash_unmute", True)},
                                   "apps": app_icons(), "favs": fav_icons()})
        # Pliki decka potrzebne do podgladu: ikony apek, ikony stron, czcionka
        m = re.fullmatch(r"/icons/([A-Za-z0-9_-]+)\.png", path)
        if m and (ICONS / f"{m[1]}.png").is_file():
            return self.send(200, (ICONS / f"{m[1]}.png").read_bytes(), "image/png", cache="max-age=3600")
        m = re.fullmatch(r"/favicons/([A-Za-z0-9]+)\.([a-z]+)", path)
        if m and m[2] in deck.FAV_CTYPE and (deck.FAV_DIR / f"{m[1]}.{m[2]}").is_file():
            return self.send(200, (deck.FAV_DIR / f"{m[1]}.{m[2]}").read_bytes(), deck.FAV_CTYPE[m[2]],
                             cache="max-age=3600", extra={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
        m = re.fullmatch(r"/fonts/([A-Za-z0-9_-]+)\.woff2", path)
        if m and (WEB / "fonts" / f"{m[1]}.woff2").is_file():
            return self.send(200, (WEB / "fonts" / f"{m[1]}.woff2").read_bytes(), "font/woff2", cache="max-age=604800")
        self.send(404, '{"error":"nie ma"}')

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 700_000:
            self.close_connection = True
            return self.json(413, {"error": "Za duzy plik (max ok. 500 KB)"})
        raw = self.rfile.read(n) if n else b""
        # Tylko nasze okno: wlasny Host + naglowek X-Deck (inna strona w przegladarce nie moze go wyslac bez zgody CORS)
        if not self.host_ok() or self.headers.get("X-Deck") != "1":
            return self.json(403, {"error": "brak dostepu"})
        path = self.path.split("?")[0]
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self.json(400, {"error": "Zle dane"})
        try:
            if path == "/api/bye":
                LAST_PING[0] = time.time() - 25        # okno zamkniete: koniec za ~5 s, chyba ze to bylo odswiezenie
                return self.json(200, {"ok": True})
            if path == "/api/buttons":
                with deck.CONFIG_LOCK:
                    if body.get("version") != mtime():
                        return self.json(409, {"error": "Przyciski zmienily sie w miedzyczasie (np. z telefonu). Wczytuje od nowa."})
                    cfg = deck.load_config()
                    nowe = zbuduj(cfg["buttons"], body.get("items"), glyphs())
                    if nowe != cfg["buttons"]:
                        HISTORIA.append(cfg["buttons"]); del HISTORIA[:-80]
                        cfg["buttons"] = nowe
                        deck.save_config(cfg)
                    return self.json(200, {"ok": True, "version": mtime(), "buttons": cfg["buttons"], "undo": len(HISTORIA)})
            if path == "/api/undo":
                with deck.CONFIG_LOCK:
                    if body.get("version") != mtime():
                        return self.json(409, {"error": "Przyciski zmienily sie w miedzyczasie (np. z telefonu). Wczytuje od nowa."})
                    if not HISTORIA:
                        return self.json(400, {"error": "Nie ma czego cofnac"})
                    cfg = deck.load_config()
                    cfg["buttons"] = HISTORIA.pop()
                    deck.save_config(cfg)
                    return self.json(200, {"ok": True, "version": mtime(), "undo": len(HISTORIA)})
            if path == "/api/options":
                with deck.CONFIG_LOCK:
                    cfg = deck.load_config()
                    for k in ("flash", "flash_unmute"):
                        if isinstance(body.get(k), bool):
                            cfg[k] = body[k]
                    deck.save_config(cfg)
                    return self.json(200, {"ok": True, "version": mtime()})
            if path == "/api/favicon":
                url = deck.normalize_url(body.get("url"))
                name = deck.fetch_favicon(url)
                return self.json(200, {"icon": f"fav:{name}" if name else None, "favs": fav_icons()})
            if path == "/api/upload":
                # Obrazek z dysku: okno zmniejsza go do PNG 192x192, tu tylko sprawdzamy i zapisujemy
                data = base64.b64decode(str(body.get("png", "")).split(",", 1)[-1], validate=True)
                if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 500_000:
                    return self.json(400, {"error": "To nie jest obrazek PNG"})
                name = hashlib.sha1(data).hexdigest()[:12] + ".png"
                deck.FAV_DIR.mkdir(exist_ok=True)
                (deck.FAV_DIR / name).write_bytes(data)
                return self.json(200, {"icon": f"fav:{name}", "favs": fav_icons()})
        except (ValueError, TypeError) as e:
            return self.json(400, {"error": str(e)})
        self.json(404, {"error": "nie ma"})


# ---------------------------------------------------------------- okno

def edge():
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe") as k:
                p = winreg.QueryValue(k, None)
                if p and Path(p).is_file():
                    return p
        except OSError:
            pass
    p = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Microsoft\Edge\Application\msedge.exe"
    return str(p) if p.is_file() else None


def mac_browser():
    """Przegladarka z trybem aplikacji (--app) na macOS."""
    for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
        for d in (Path("/Applications"), Path.home() / "Applications"):
            exe = d / f"{name}.app" / "Contents" / "MacOS" / name
            if exe.is_file():
                return str(exe)
    return None


def otworz_okno():
    url = f"http://{HOST}:{PORT}/"
    if deck.MAC:
        e = mac_browser()
        profil = Path.home() / "Library" / "Application Support" / "DeckUstawienia"
    elif deck.WIN:
        e = edge()
        profil = Path(os.environ.get("LOCALAPPDATA", str(ROOT))) / "DeckUstawienia"
    else:
        e = None
    if not e:
        import webbrowser
        webbrowser.open(url)   # zwykla karta (na Macu np. Safari); zamkniecie karty = koniec programu
        return
    subprocess.Popen([e, f"--app={url}", f"--user-data-dir={profil}", "--window-size=1320,860",
                      "--no-first-run", "--no-default-browser-check", "--disable-features=msEdgeStartupBoost"],
                     creationflags=deck.NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def pilnuj():
    """Koniec programu, gdy okno sie zamknie (przestaje pytac co 3 s)."""
    while True:
        time.sleep(2)
        cisza = time.time() - LAST_PING[0]
        if (SEEN[0] and cisza > 30) or (not SEEN[0] and cisza > 90):
            os._exit(0)


def main():
    ThreadingHTTPServer.allow_reuse_address = not deck.WIN
    ThreadingHTTPServer.daemon_threads = True
    try:
        srv = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        otworz_okno()          # juz dziala: tylko pokaz okno
        return
    threading.Thread(target=pilnuj, daemon=True).start()
    if "--bez-okna" not in sys.argv:
        otworz_okno()
    srv.serve_forever()


if __name__ == "__main__":
    main()
