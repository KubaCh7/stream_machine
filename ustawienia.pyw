"""
Deck - ustawienia: okno na komputerze do ukladania przyciskow decka.
Odpalasz kiedy chcesz (skrot "Deck - ustawienia" na pulpicie). Deck dziala bez niego.

- przeciaganie przyciskow (kolejnosc, przenoszenie miedzy grupami)
- ikony i kolory
- wlasne strony (adres, nazwa, okno prywatne, ikona strony)
- aplikacje z komputera (lista z menu Start albo dowolny plik z dysku)

Zmiany ida od razu do config.json; telefon sam je wczytuje (co 2 s sprawdza config).
Okno to Edge w trybie aplikacji. Zamkniecie okna = koniec programu.
"""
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
import panel  # noqa: E402  (logika ustawien, ta sama co na telefonie pod /ustawienia)
panel.deck = deck
ROOT = deck.ROOT       # folder decka (przy "Deck ustawienia.exe": folder obok exe)

PORT = 8091
HOST = "127.0.0.1"
UI = ROOT / "ustawienia.html"
WEB = deck.WEB
ICONS = WEB / "icons"

# ---------------------------------------------------------------- serwer okna

LAST_PING = [time.time()]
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
            return self.json(200, {"config": panel.mtime()})
        r = panel.get(path)
        if r:
            return self.json(*r)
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
        if path == "/api/bye":
            LAST_PING[0] = time.time() - 25        # okno zamkniete: koniec za ~5 s, chyba ze to bylo odswiezenie
            return self.json(200, {"ok": True})
        r = panel.post(path, body)
        if r:
            return self.json(*r)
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
