"""
Zrzuty prototypu w dokladnym rozmiarze telefonu/komputera (Edge headless + DevTools, bez dodatkowych bibliotek).
Uzycie: python prototypy/zrzuty.py
"""
import base64, json, os, socket, struct, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

TU = Path(__file__).resolve().parent
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9333
URL = (TU / "ustawienia-v2.html").as_uri()
OUT = TU / "screeny"
# Telefon zawsze na lezaco (800x360), jak stoi w uchwycie
SHOTS = [("telefon", 800, 360, True, s) for s in ("glowna", "edycja", "dodaj1", "dodaj2", "deck", "cofnij")] + \
        [("komputer", 1280, 800, False, s) for s in ("glowna", "edycja", "dodaj1")]


class CDP:
    def __init__(self, ws_url):
        host, path = ws_url[5:].split("/", 1)
        h, p = host.split(":")
        self.s = socket.create_connection((h, int(p)))
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.send(f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            self.buf += self.s.recv(4096)
        self.buf = self.buf.split(b"\r\n\r\n", 1)[1]
        self.n = 0

    def _read(self, k):
        while len(self.buf) < k:
            self.buf += self.s.recv(1 << 20)
        out, self.buf = self.buf[:k], self.buf[k:]
        return out

    def _frame(self):
        b0, b1 = self._read(2)
        n = b1 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        return b0 & 0x0F, self._read(n)

    def call(self, method, **params):
        self.n += 1
        msg = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        mask = os.urandom(4)
        L = len(msg)
        hdr = bytes([0x81]) + (bytes([0x80 | L]) if L < 126 else bytes([0x80 | 126]) + struct.pack(">H", L) if L < 65536
                               else bytes([0x80 | 127]) + struct.pack(">Q", L))
        self.s.send(hdr + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(msg)))
        data = b""
        while True:
            op, payload = self._frame()
            data += payload
            if op == 0 and not data:
                continue
            try:
                d = json.loads(data)
            except ValueError:
                continue          # ramka podzielona: czekamy na reszte
            data = b""
            if d.get("id") == self.n:
                return d.get("result", d)


prof = tempfile.mkdtemp(prefix="edge-cdp-")
proc = subprocess.Popen([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--remote-debugging-port={PORT}",
                         f"--user-data-dir={prof}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json"))
            page = [t for t in tabs if t["type"] == "page"][0]
            break
        except Exception:
            time.sleep(0.2)
    c = CDP(page["webSocketDebuggerUrl"])
    c.call("Page.enable")
    OUT.mkdir(exist_ok=True)
    for kind, w, h, mobile, state in SHOTS:
        c.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=2, mobile=mobile)
        c.call("Page.navigate", url=URL + "#" + state)
        time.sleep(1.2)
        c.call("Runtime.evaluate", expression="show(location.hash.slice(1))")
        time.sleep(0.6)                          # animacje arkusza (260 ms)
        png = base64.b64decode(c.call("Page.captureScreenshot", format="png")["data"])
        (OUT / f"{kind}-{state}.png").write_bytes(png)
        print("zapisano", f"{kind}-{state}.png", len(png))
finally:
    proc.kill()
