"""
"Teraz gra" dla decka (Windows): tytul, wykonawca, pozycja, dlugosc i okladka z systemowej sesji multimediow
(System Media Transport Controls - to samo, co Windows pokazuje przy klawiszach glosnosci), oraz przewijanie utworu.

Czyta przez PyWinRT (pakiety winrt-*, oficjalne od Microsoftu) w watku serwera: ok. 10-15 MB RAM.
Gdy PyWinRT nie ma, zapasowo przez wbudowany PowerShell (ok. 90 MB, osobny proces).
Odczyt dziala tylko, gdy telefon korzysta z decka, i sam sie wylacza po 2 minutach ciszy.
"""
import base64
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if WIN else 0

_WSTEP = r"""
$ErrorActionPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); [void]$task.Wait(5000); $task.Result }
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
[void][Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
$TM = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
$TP = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]
$m = Await ($TM::RequestAsync()) ($TM)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
"""

PS_PETLA = _WSTEP + r"""
$last = ''
while ($true) {
  $s = $m.GetCurrentSession()
  if ($s) {
    $p = Await ($s.TryGetMediaPropertiesAsync()) ($TP)
    $t = $s.GetTimelineProperties(); $pb = $s.GetPlaybackInfo()
    $playing = [string]$pb.PlaybackStatus -eq 'Playing'
    $pos = $t.Position.TotalSeconds
    if ($playing -and $t.LastUpdatedTime.Year -gt 2000) { $pos += ([DateTimeOffset]::Now - $t.LastUpdatedTime).TotalSeconds }
    $key = "$($s.SourceAppUserModelId)|$($p.Artist)|$($p.Title)"
    $cover = $null
    if ($key -ne $last) {
      $last = $key; $cover = ''
      if ($p.Thumbnail) {
        try {
          $st = Await ($p.Thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
          $ns = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($st); $ms = New-Object IO.MemoryStream; $ns.CopyTo($ms)
          if ($ms.Length -lt 600000) { $cover = [Convert]::ToBase64String($ms.ToArray()) }
        } catch { }
      }
    }
    $o = [ordered]@{ app = [string]$s.SourceAppUserModelId; title = [string]$p.Title; artist = [string]$p.Artist; pos = [math]::Round($pos, 1);
      dur = [math]::Round(($t.EndTime - $t.StartTime).TotalSeconds, 1); playing = $playing; seek = [bool]$pb.Controls.IsPlaybackPositionEnabled; key = $key; cover = $cover }
  } else { $o = [ordered]@{ none = $true }; $last = '' }
  [Console]::Out.WriteLine(($o | ConvertTo-Json -Compress)); [Console]::Out.Flush()
  Start-Sleep -Milliseconds 1000
}
"""

PS_SEEK = _WSTEP + r"""
$s = $m.GetCurrentSession()
if ($s) { [void](Await ($s.TryChangePlaybackPositionAsync([long]([double]$args[0] * 10000000))) ([bool])) }
"""

def _skrypt(nazwa, tresc):
    """Skrypt PowerShell w folderze tymczasowym (z BOM, zeby polskie znaki byly dobrze)."""
    p = Path(tempfile.gettempdir()) / nazwa
    if not p.is_file() or p.read_text(encoding="utf-8-sig") != tresc:
        p.write_text(tresc, encoding="utf-8-sig")
    return p


# Ladne nazwy aplikacji (SourceAppUserModelId)
NAZWY = {"spotify": "Spotify", "brave": "Brave", "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "308046b0af4a39cb": "Firefox",
         "zunemusic": "Media Player", "vlc": "VLC", "discord": "Discord", "tidal": "Tidal", "deezer": "Deezer", "applemusic": "Apple Music"}


def nazwa_apki(aumid):
    a = (aumid or "").lower()
    for k, v in NAZWY.items():
        if k in a:
            return v
    return (aumid or "").split("!")[0].split("\\")[-1].replace(".exe", "").split("_")[0][:20]


try:
    import asyncio
    from winrt.windows.media.control import (GlobalSystemMediaTransportControlsSessionManager as _MGR,
                                             GlobalSystemMediaTransportControlsSessionPlaybackStatus as _STATUS)
    from winrt.windows.storage.streams import Buffer as _Buffer, InputStreamOptions as _ISO
    PYWINRT = WIN
except Exception:          # brak pakietow winrt albo nie Windows
    PYWINRT = False


_PROC = {}   # nazwa -> (czas sprawdzenia, czy dziala)


def proces_dziala(nazwa="spotify.exe"):
    """Czy proces o tej nazwie dziala (Windows, bez PowerShella; wynik trzymany 0.8 s).
    Gdy nie da sie sprawdzic, zwraca True, zeby niczego nie psuc."""
    if not WIN:
        return True
    nazwa = nazwa.lower()
    t, ok = _PROC.get(nazwa, (0.0, True))
    if time.time() - t < 0.8:
        return ok
    try:
        import ctypes
        from ctypes import wintypes

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]
        k32 = ctypes.windll.kernel32
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        for f in (k32.Process32FirstW, k32.Process32NextW):
            f.argtypes, f.restype = [wintypes.HANDLE, ctypes.POINTER(PE)], wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        snap = k32.CreateToolhelp32Snapshot(2, 0)
        if not snap or snap == wintypes.HANDLE(-1).value:
            return True
        try:
            e = PE(); e.dwSize = ctypes.sizeof(PE)
            ok, more = False, k32.Process32FirstW(snap, ctypes.byref(e))
            while more:
                if e.szExeFile.lower() == nazwa:
                    ok = True
                    break
                more = k32.Process32NextW(snap, ctypes.byref(e))
        finally:
            k32.CloseHandle(snap)
    except Exception:
        return True
    _PROC[nazwa] = (time.time(), ok)
    return ok


class TerazGraWinRT:
    """Ta sama obsluga co TerazGra, ale w watku serwera przez PyWinRT (bez PowerShella).
    zrodlo: "spotify" = tylko sesja Spotify (inaczej nic), "wszystko" = to, co Windows uzna za biezace."""

    zrodlo = "spotify"

    def _sesja(self, mgr):
        if self.zrodlo == "spotify":
            if not proces_dziala("spotify.exe"):   # Spotify zamkniety: Windows potrafi chwile trzymac stara sesje
                return None
            for s in mgr.get_sessions():
                if "spotify" in (s.source_app_user_model_id or "").lower():
                    return s
            return None
        return mgr.get_current_session()

    def __init__(self):
        self.lock = threading.Lock()
        self.stan, self.kiedy = None, 0.0
        self.okladka, self.wersja = b"", ""
        self.ostatnio_uzyte = 0.0
        self.loop = None
        self.watek = None

    def _start(self):
        if self.watek and self.watek.is_alive():
            return
        self.watek = threading.Thread(target=lambda: asyncio.run(self._petla()), daemon=True)
        self.watek.start()

    async def _petla(self):
        self.loop = asyncio.get_running_loop()
        mgr = await _MGR.request_async()
        last = None
        while time.time() - self.ostatnio_uzyte < 120:
            d = {"none": True}
            try:
                s = self._sesja(mgr)
                if s:
                    p = await s.try_get_media_properties_async()
                    tl, pb = s.get_timeline_properties(), s.get_playback_info()
                    playing = pb.playback_status == _STATUS.PLAYING
                    pos = tl.position.total_seconds()
                    if playing and tl.last_updated_time.year > 2000:
                        from datetime import datetime, timezone
                        pos += (datetime.now(timezone.utc) - tl.last_updated_time).total_seconds()
                    key = (s.source_app_user_model_id, p.artist, p.title)
                    if key != last:
                        last = key
                        raw = b""
                        if p.thumbnail:
                            try:
                                st = await p.thumbnail.open_read_async()
                                if 0 < st.size < 600_000:
                                    buf = _Buffer(st.size)
                                    await st.read_async(buf, st.size, _ISO.READ_AHEAD)
                                    raw = bytes(memoryview(buf))
                            except Exception:
                                raw = b""
                        with self.lock:
                            self.okladka = raw
                            self.wersja = hashlib.sha1(raw).hexdigest()[:10] if raw else ""
                    d = {"app": s.source_app_user_model_id, "title": p.title, "artist": p.artist, "pos": round(pos, 1),
                         "dur": round((tl.end_time - tl.start_time).total_seconds(), 1), "playing": playing,
                         "seek": bool(pb.controls.is_playback_position_enabled)}
                else:
                    last = None
            except Exception:
                pass
            with self.lock:
                self.stan, self.kiedy = d, time.time()
            await asyncio.sleep(0.5)   # szybciej widac Play/Pauza i nowy utwor
        with self.lock:
            self.stan = None
        self.loop = None

    def zatrzymaj(self):
        self.ostatnio_uzyte = 0

    def teraz(self):
        self.ostatnio_uzyte = time.time()
        self._start()
        with self.lock:
            d = dict(self.stan) if self.stan else None
            kiedy, wersja = self.kiedy, self.wersja
        if not d or d.get("none"):
            return None
        if d.get("playing") and d.get("dur"):
            d["pos"] = round(min(d["dur"], d["pos"] + (time.time() - kiedy)), 1)
        d["appName"] = nazwa_apki(d.get("app"))
        d["cover"] = wersja
        return d

    def przewin(self, sekundy):
        loop = self.loop
        if not loop:
            return False
        sekundy = max(0.0, float(sekundy))

        async def seek():
            s = self._sesja(await _MGR.request_async())
            return bool(s and await s.try_change_playback_position_async(int(sekundy * 10_000_000)))
        try:
            ok = asyncio.run_coroutine_threadsafe(seek(), loop).result(timeout=5)
        except Exception:
            return False
        with self.lock:
            if self.stan and not self.stan.get("none"):
                self.stan["pos"] = sekundy; self.kiedy = time.time()
        return ok


    def steruj(self, akcja):
        """Play/Pauza, Nastepny, Poprzedni prosto w wybranej sesji (np. tylko Spotify). False = brak sesji."""
        loop = self.loop
        if not loop:
            return False

        async def zrob():
            s = self._sesja(await _MGR.request_async())
            if not s:
                return False
            if akcja == "play_pause":
                return bool(await s.try_toggle_play_pause_async())
            if akcja == "next":
                return bool(await s.try_skip_next_async())
            if akcja == "prev":
                return bool(await s.try_skip_previous_async())
            return False
        try:
            ok = asyncio.run_coroutine_threadsafe(zrob(), loop).result(timeout=5)
        except Exception:
            return False
        if ok and akcja == "play_pause":
            with self.lock:
                if self.stan and not self.stan.get("none"):
                    self.stan["playing"] = not self.stan.get("playing"); self.kiedy = time.time()
        return ok


class TerazGra:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.stan = None          # ostatni odczyt
        self.kiedy = 0.0          # kiedy przyszedl (do liczenia pozycji)
        self.okladka = b""
        self.wersja = ""
        self.ostatnio_uzyte = 0.0

    # Pomocnik startuje przy pierwszym pytaniu telefonu i gasnie po 2 min bez pytan
    def _start(self):
        if self.proc and self.proc.poll() is None:
            return
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_skrypt("deck-muzyka.ps1", PS_PETLA))],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        threading.Thread(target=self._czytaj, args=(self.proc,), daemon=True).start()
        threading.Thread(target=self._pilnuj, daemon=True).start()

    def _czytaj(self, proc):
        for line in proc.stdout:
            try:
                d = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            with self.lock:
                if d.get("cover") is not None:
                    raw = b""
                    try:
                        raw = base64.b64decode(d["cover"]) if d["cover"] else b""
                    except ValueError:
                        pass
                    self.okladka = raw
                    self.wersja = hashlib.sha1(raw).hexdigest()[:10] if raw else ""
                d.pop("cover", None)
                self.stan, self.kiedy = d, time.time()

    def _pilnuj(self):
        while self.proc and self.proc.poll() is None:
            time.sleep(10)
            if time.time() - self.ostatnio_uzyte > 120:
                self.zatrzymaj()

    def zatrzymaj(self):
        p = self.proc
        self.proc = None
        if p and p.poll() is None:
            p.kill()
        with self.lock:
            self.stan = None

    def teraz(self):
        """Stan dla telefonu (pozycja przeliczona na 'teraz'); None, gdy nic nie wiadomo."""
        if not WIN:
            return None
        self.ostatnio_uzyte = time.time()
        try:
            self._start()
        except OSError:
            return None
        with self.lock:
            d = dict(self.stan) if self.stan else None
            kiedy, wersja = self.kiedy, self.wersja
        if not d or d.get("none"):
            return None
        if d.get("playing"):
            d["pos"] = round(min(d.get("dur") or 0, d.get("pos", 0) + (time.time() - kiedy)), 1) if d.get("dur") else d.get("pos", 0)
        d["appName"] = nazwa_apki(d.get("app"))
        d["cover"] = wersja
        d.pop("key", None)
        return d

    def przewin(self, sekundy):
        if not WIN:
            return False
        sekundy = max(0.0, float(sekundy))
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_skrypt("deck-przewin.ps1", PS_SEEK)), str(sekundy)],
                           capture_output=True, timeout=10, creationflags=NO_WINDOW)
        with self.lock:                      # od razu pokaz nowa pozycje (zanim pomocnik odczyta)
            if self.stan:
                self.stan["pos"] = sekundy; self.kiedy = time.time()
        return r.returncode == 0


MAC = sys.platform == "darwin"

# Spotify na Macu: jeden osascript zwraca stan, tytul, wykonawce, dlugosc (ms), pozycje (s), okladke i id utworu
OSA_SPOTIFY = """tell application "Spotify"
set t to current track
return (player state as text) & linefeed & (name of t) & linefeed & (artist of t) & linefeed & ((duration of t) as text) & linefeed & ((player position) as text) & linefeed & (artwork url of t) & linefeed & (id of t)
end tell"""
OSA_STERUJ = {"play_pause": "playpause", "next": "next track", "prev": "previous track"}


class TerazGraMac:
    """"Teraz gra" na macOS: Spotify przez AppleScript (bez dodatkowych bibliotek).
    Najpierw pgrep, zeby nie budzic Spotify i nie wywolac okna "Gdzie jest Spotify?", gdy go nie ma."""

    zrodlo = "spotify"

    def __init__(self):
        self.lock = threading.Lock()
        self.stan, self.kiedy = None, 0.0
        self.okladka, self.wersja = b"", ""
        self.ostatnio_uzyte = 0.0
        self.watek = None
        self.utwor = ""

    @staticmethod
    def dziala():
        try:
            return subprocess.run(["pgrep", "-x", "Spotify"], capture_output=True, timeout=3).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    @staticmethod
    def _osa(skrypt, *argv):
        r = subprocess.run(["osascript", "-e", skrypt, *argv], capture_output=True, text=True, timeout=5)
        return r.stdout.rstrip("\n") if r.returncode == 0 else None

    def _start(self):
        if self.watek and self.watek.is_alive():
            return
        self.watek = threading.Thread(target=self._petla, daemon=True)
        self.watek.start()

    def _petla(self):
        while time.time() - self.ostatnio_uzyte < 120:
            d = {"none": True}
            try:
                out = self._osa(OSA_SPOTIFY) if self.dziala() else None
                p = out.split("\n") if out else []
                if len(p) >= 7 and p[1]:
                    liczba = lambda s: float(s.strip().replace(",", ".") or 0)
                    d = {"app": "Spotify", "title": p[1], "artist": p[2], "pos": round(liczba(p[4]), 1),
                         "dur": round(liczba(p[3]) / 1000, 1), "playing": p[0].strip() == "playing", "seek": True}
                    if p[6] != self.utwor:
                        self.utwor = p[6]
                        self._okladka(p[5])
            except Exception:
                pass
            with self.lock:
                self.stan, self.kiedy = d, time.time()
            time.sleep(1)
        with self.lock:
            self.stan = None
        self.utwor = ""

    def _okladka(self, url):
        raw = b""
        if url.startswith("https://"):
            try:
                import urllib.request
                with urllib.request.urlopen(url, timeout=5) as r:
                    raw = r.read(600_001)
                if len(raw) > 600_000:
                    raw = b""
            except Exception:
                raw = b""
        with self.lock:
            self.okladka = raw
            self.wersja = hashlib.sha1(raw).hexdigest()[:10] if raw else ""

    def zatrzymaj(self):
        self.ostatnio_uzyte = 0

    def teraz(self):
        self.ostatnio_uzyte = time.time()
        self._start()
        with self.lock:
            d = dict(self.stan) if self.stan else None
            kiedy, wersja = self.kiedy, self.wersja
        if not d or d.get("none"):
            return None
        if d.get("playing") and d.get("dur"):
            d["pos"] = round(min(d["dur"], d["pos"] + (time.time() - kiedy)), 1)
        d["appName"] = "Spotify"
        d["cover"] = wersja
        return d

    def przewin(self, sekundy):
        if not self.dziala():
            return False
        sekundy = max(0, int(float(sekundy)))
        ok = self._osa('on run argv\ntell application "Spotify" to set player position to (item 1 of argv as integer)\nend run',
                       str(sekundy)) is not None
        with self.lock:
            if ok and self.stan and not self.stan.get("none"):
                self.stan["pos"] = sekundy; self.kiedy = time.time()
        return ok

    def steruj(self, akcja):
        """Play/Pauza, Nastepny, Poprzedni prosto w Spotify. False = Spotify nie jest wlaczony."""
        if akcja not in OSA_STERUJ or not self.dziala():
            return False
        ok = self._osa('tell application "Spotify" to ' + OSA_STERUJ[akcja]) is not None
        if ok and akcja == "play_pause":
            with self.lock:
                if self.stan and not self.stan.get("none"):
                    self.stan["playing"] = not self.stan.get("playing"); self.kiedy = time.time()
        return ok


def nowa():
    """Windows: lekka wersja (PyWinRT), a gdy jej nie ma - zapasowa przez PowerShell. macOS: Spotify przez AppleScript."""
    if MAC:
        return TerazGraMac()
    return TerazGraWinRT() if PYWINRT else TerazGra()


if __name__ == "__main__":
    t = nowa()
    print("PyWinRT:", PYWINRT)
    for _ in range(6):
        print(json.dumps(t.teraz(), ensure_ascii=False), len(t.okladka), "B okladki")
        time.sleep(1)
    t.zatrzymaj()
