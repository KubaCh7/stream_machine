"""
Baterie urzadzen bezprzewodowych dla decka (tylko Windows, bez dodatkowych bibliotek):
- myszka / klawiatura / sluchawki Logitech: z G HUB (lokalny websocket ws://127.0.0.1:9010, ten sam co uzywa G HUB),
- sluchawki SteelSeries Arctis Nova Pro Wireless: ze stacji bazowej przez HID (zapytanie 0x06 0xB0, jak HeadsetControl).

Czytane w tle raz na minute i tylko wtedy, gdy telefon korzysta z decka. Zuzycie: ulamek sekundy na minute, bez nowych procesow.
Wynik: lista [{"kind": "mouse|keyboard|headset", "name": "...", "pct": 0-100, "charging": bool}].
"""
import base64
import json
import os
import socket
import struct
import sys
import time

WIN = sys.platform == "win32"
KINDS = {"MOUSE": "mouse", "KEYBOARD": "keyboard", "HEADSET": "headset"}


# ---------------------------------------------------------------- Logitech G HUB

def _ws(host, port):
    s = socket.create_connection((host, port), timeout=2)
    key = base64.b64encode(os.urandom(16)).decode()
    s.send((f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: json\r\nOrigin: file://\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        part = s.recv(4096)
        if not part:
            raise OSError("G HUB zamknal polaczenie")
        buf += part
    head, rest = buf.split(b"\r\n\r\n", 1)
    if b" 101 " not in head.split(b"\r\n", 1)[0]:
        raise OSError("G HUB nie przyjal polaczenia")
    return s, rest


def _send(s, obj):
    msg = json.dumps(obj).encode()
    mask = os.urandom(4)
    n = len(msg)
    hdr = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n))
    s.send(hdr + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(msg)))


def _messages(s, buf, until):
    """Odbiera ramki do czasu 'until' (time.time()); zwraca liste slownikow."""
    out = []
    while time.time() < until:
        s.settimeout(max(0.05, until - time.time()))
        try:
            while True:
                if len(buf) >= 2:
                    n = buf[1] & 0x7F
                    off = 2
                    if n == 126 and len(buf) >= 4:
                        n = struct.unpack(">H", buf[2:4])[0]; off = 4
                    elif n == 127 and len(buf) >= 10:
                        n = struct.unpack(">Q", buf[2:10])[0]; off = 10
                    elif n >= 126:
                        n = None
                    if n is not None and len(buf) >= off + n:
                        try:
                            out.append(json.loads(buf[off:off + n]))
                        except ValueError:
                            pass
                        buf = buf[off + n:]
                        return out, buf
                part = s.recv(65536)
                if not part:
                    return out, buf
                buf += part
        except socket.timeout:
            break
    return out, buf


def logitech():
    s, buf = _ws("127.0.0.1", 9010)
    try:
        _send(s, {"msgId": "", "verb": "GET", "path": "/devices/list"})
        devs, end = [], time.time() + 2
        while time.time() < end and not devs:
            msgs, buf = _messages(s, buf, end)
            for m in msgs:
                if m.get("path") == "/devices/list":
                    devs = [d for d in m.get("payload", {}).get("deviceInfos", []) if d.get("capabilities", {}).get("hasBatteryStatus")]
                    if not devs:
                        return []
        for d in devs:
            _send(s, {"msgId": "", "verb": "GET", "path": f"/battery/{d['id']}/state"})
        wyniki, end = {}, time.time() + 2
        while time.time() < end and len(wyniki) < len(devs):
            msgs, buf = _messages(s, buf, end)
            for m in msgs:
                p = m.get("payload") or {}
                if str(m.get("path", "")).startswith("/battery/") and m.get("result", {}).get("code") == "SUCCESS" and "percentage" in p:
                    wyniki[p.get("deviceId")] = p
        out = []
        for d in devs:
            p = wyniki.get(d["id"])
            if p:
                out.append({"kind": KINDS.get(d.get("deviceType"), "other"), "name": d.get("displayName", "Logitech"),
                            "pct": int(p["percentage"]), "charging": bool(p.get("charging"))})
        return out
    finally:
        s.close()


# ---------------------------------------------------------------- SteelSeries Arctis Nova Pro Wireless (HID)

ARCTIS = {"pid_12e0": "Arctis Nova Pro", "pid_12e5": "Arctis Nova Pro"}   # stacja bazowa PC / Xbox


def _hid_paths(vid):
    import ctypes
    import ctypes.wintypes as wt
    hid = ctypes.WinDLL("hid"); setup = ctypes.WinDLL("setupapi")

    class GUID(ctypes.Structure):
        _fields_ = [("D1", ctypes.c_ulong), ("D2", ctypes.c_ushort), ("D3", ctypes.c_ushort), ("D4", ctypes.c_ubyte * 8)]

    class DID(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("Guid", GUID), ("Flags", wt.DWORD), ("Reserved", ctypes.c_void_p)]

    g = GUID(); hid.HidD_GetHidGuid(ctypes.byref(g))
    setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    h = setup.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)
    paths, i = [], 0
    try:
        while True:
            d = DID(); d.cbSize = ctypes.sizeof(DID)
            if not setup.SetupDiEnumDeviceInterfaces(ctypes.c_void_p(h), None, ctypes.byref(g), i, ctypes.byref(d)):
                break
            i += 1
            need = wt.DWORD()
            setup.SetupDiGetDeviceInterfaceDetailW(ctypes.c_void_p(h), ctypes.byref(d), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if setup.SetupDiGetDeviceInterfaceDetailW(ctypes.c_void_p(h), ctypes.byref(d), buf, need, None, None):
                p = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                if vid in p.lower():
                    paths.append(p)
    finally:
        setup.SetupDiDestroyDeviceInfoList(ctypes.c_void_p(h))
    return paths


def arctis():
    import ctypes
    import ctypes.wintypes as wt
    k32 = ctypes.WinDLL("kernel32", use_last_error=True); hid = ctypes.WinDLL("hid")
    k32.CreateFileW.restype = wt.HANDLE
    k32.CreateEventW.restype = wt.HANDLE

    class CAPS(ctypes.Structure):
        _fields_ = [("Usage", ctypes.c_ushort), ("UsagePage", ctypes.c_ushort), ("InLen", ctypes.c_ushort), ("OutLen", ctypes.c_ushort),
                    ("FeatLen", ctypes.c_ushort), ("Reserved", ctypes.c_ushort * 17), ("rest", ctypes.c_ushort * 10)]

    class OVL(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", wt.DWORD), ("OffsetHigh", wt.DWORD), ("hEvent", wt.HANDLE)]

    def io(handle, write, data, size):
        """Zapis albo odczyt z limitem czasu 1 s (urzadzenie moze nie odpowiedziec)."""
        ov = OVL(); ov.hEvent = k32.CreateEventW(None, True, False, None)
        try:
            buf = (ctypes.c_ubyte * size)(*data) if write else (ctypes.c_ubyte * size)()
            n = wt.DWORD()
            fn = k32.WriteFile if write else k32.ReadFile
            if not fn(wt.HANDLE(handle), buf, size, ctypes.byref(n), ctypes.byref(ov)):
                if ctypes.get_last_error() != 997:            # ERROR_IO_PENDING
                    return None
                if k32.WaitForSingleObject(wt.HANDLE(ov.hEvent), 1000) != 0:
                    k32.CancelIo(wt.HANDLE(handle)); return None
                if not k32.GetOverlappedResult(wt.HANDLE(handle), ctypes.byref(ov), ctypes.byref(n), False):
                    return None
            return bytes(buf)[:n.value]
        finally:
            k32.CloseHandle(wt.HANDLE(ov.hEvent))

    out = []
    for p in _hid_paths("vid_1038"):
        pl = p.lower()
        name = next((v for k, v in ARCTIS.items() if k in pl), None)
        if not name or "mi_04" not in pl:
            continue
        hd = k32.CreateFileW(p, 0xC0000000, 3, None, 3, 0x40000000, None)     # odczyt/zapis, wspolny, OVERLAPPED
        if hd in (None, wt.HANDLE(-1).value):
            continue
        try:
            caps, pp = CAPS(), ctypes.c_void_p()
            if not hid.HidD_GetPreparsedData(wt.HANDLE(hd), ctypes.byref(pp)):
                continue
            hid.HidP_GetCaps(pp, ctypes.byref(caps)); hid.HidD_FreePreparsedData(pp)
            if caps.UsagePage != 0xFFC0 or not caps.OutLen or not caps.InLen:
                continue
            if io(hd, True, [0x06, 0xB0] + [0] * (caps.OutLen - 2), caps.OutLen) is None:
                continue
            for _ in range(6):                                   # pomin inne raporty, czekaj na odpowiedz 06 B0
                r = io(hd, False, None, caps.InLen)
                if not r:
                    break
                if len(r) > 15 and r[0] == 0x06 and r[1] == 0xB0:
                    poziom, stan = r[6], r[15]                   # poziom 0-8; stan 8 = sluchawki polaczone
                    if poziom or stan == 0x08:
                        out.append({"kind": "headset", "name": name, "pct": min(100, int(poziom * 100 / 8 + 0.5)), "charging": False})
                    break
        finally:
            k32.CloseHandle(wt.HANDLE(hd))
        if out:
            break
    return out


def odczytaj():
    """Wszystkie zrodla; blad jednego nie psuje reszty."""
    if not WIN:
        return []
    out = []
    for zrodlo in (arctis, logitech):
        try:
            out += zrodlo()
        except Exception:
            pass
    porzadek = {"headset": 0, "mouse": 1, "keyboard": 2}
    return sorted(out, key=lambda d: porzadek.get(d["kind"], 3))


if __name__ == "__main__":
    t = time.time()
    print(json.dumps(odczytaj(), ensure_ascii=False), f"({time.time() - t:.2f} s)")
