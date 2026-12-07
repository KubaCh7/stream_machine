"""
Glosnosc jednej aplikacji (np. Spotify) - to samo co suwak tej aplikacji w Mikserze glosnosci Windowsa.
Core Audio (IAudioSessionManager2 -> sesje -> ISimpleAudioVolume) przez ctypes, bez dodatkowych bibliotek.
Przeszukuje wszystkie aktywne wyjscia dzwieku (np. SteelSeries Sonar ma kilka wirtualnych).
"""
import ctypes
import sys
from ctypes import wintypes

WIN = sys.platform == "win32"


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


def _guid(s):
    g = GUID()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
    return g


def _call(obj, index, *args, argtypes=()):
    vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])
    return fn(obj, *args)


def _release(o):
    if o and o.value:
        _call(o, 2)


def _proces(pid):
    """Nazwa pliku procesu (np. spotify.exe)."""
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024); n = wintypes.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value.rsplit("\\", 1)[-1].lower()
        return ""
    finally:
        k32.CloseHandle(h)


def _sesje(exe):
    """Lista wskaznikow ISimpleAudioVolume dla sesji danej aplikacji (trzeba je potem zwolnic)."""
    ole32 = ctypes.windll.ole32
    out = []
    enum = ctypes.c_void_p(); coll = ctypes.c_void_p()
    try:
        ole32.CoCreateInstance(ctypes.byref(_guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")), None, 23,
                               ctypes.byref(_guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), ctypes.byref(enum))
        # EnumAudioEndpoints(eRender, DEVICE_STATE_ACTIVE)
        _call(enum, 3, 0, 1, ctypes.byref(coll), argtypes=(ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)))
        count = wintypes.UINT()
        _call(coll, 3, ctypes.byref(count), argtypes=(ctypes.POINTER(wintypes.UINT),))
        iid_mgr = _guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")      # IAudioSessionManager2
        iid_ctl2 = _guid("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")     # IAudioSessionControl2
        iid_vol = _guid("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")      # ISimpleAudioVolume
        for d in range(count.value):
            dev = ctypes.c_void_p(); mgr = ctypes.c_void_p(); senum = ctypes.c_void_p()
            try:
                _call(coll, 4, d, ctypes.byref(dev), argtypes=(wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)))
                _call(dev, 3, ctypes.byref(iid_mgr), 23, None, ctypes.byref(mgr),
                      argtypes=(ctypes.POINTER(GUID), wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)))
                _call(mgr, 5, ctypes.byref(senum), argtypes=(ctypes.POINTER(ctypes.c_void_p),))       # GetSessionEnumerator
                n = ctypes.c_int()
                _call(senum, 3, ctypes.byref(n), argtypes=(ctypes.POINTER(ctypes.c_int),))
                for i in range(n.value):
                    ctl = ctypes.c_void_p(); ctl2 = ctypes.c_void_p()
                    try:
                        _call(senum, 4, i, ctypes.byref(ctl), argtypes=(ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)))
                        _call(ctl, 0, ctypes.byref(iid_ctl2), ctypes.byref(ctl2), argtypes=(ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)))
                        pid = wintypes.DWORD()
                        _call(ctl2, 14, ctypes.byref(pid), argtypes=(ctypes.POINTER(wintypes.DWORD),))     # GetProcessId
                        if pid.value and _proces(pid.value) == exe:
                            vol = ctypes.c_void_p()
                            _call(ctl, 0, ctypes.byref(iid_vol), ctypes.byref(vol), argtypes=(ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)))
                            out.append(vol)
                    except OSError:
                        pass
                    finally:
                        _release(ctl2); _release(ctl)
            except OSError:
                pass
            finally:
                _release(senum); _release(mgr); _release(dev)
    except OSError:
        pass
    finally:
        _release(coll); _release(enum)
    return out


def glosnosc(exe="spotify.exe", level=None, step=None):
    """Glosnosc aplikacji 0-100 (i wyciszenie). level ustawia, step zmienia o tyle. None, gdy aplikacja nie gra/nie dziala."""
    if not WIN:
        return None
    ole32 = ctypes.windll.ole32
    ole32.CoInitialize(None)
    vols = []
    try:
        vols = _sesje(exe.lower())
        if not vols:
            return None
        cur = ctypes.c_float()
        _call(vols[0], 4, ctypes.byref(cur), argtypes=(ctypes.POINTER(ctypes.c_float),))       # GetMasterVolume
        if step is not None:
            level = cur.value * 100 + step
        if level is not None:
            v = ctypes.c_float(max(0.0, min(100.0, float(level))) / 100)
            for vol in vols:
                _call(vol, 3, v, None, argtypes=(ctypes.c_float, ctypes.c_void_p))                # SetMasterVolume
            cur = v
        muted = wintypes.BOOL()
        _call(vols[0], 6, ctypes.byref(muted), argtypes=(ctypes.POINTER(wintypes.BOOL),))      # GetMute
        return {"level": round(cur.value * 100), "muted": bool(muted.value)}
    finally:
        for v in vols:
            _release(v)
        ole32.CoUninitialize()


if __name__ == "__main__":
    print("Spotify:", glosnosc("spotify.exe"))
