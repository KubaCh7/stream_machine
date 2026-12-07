"""
Glosnosc Spotify przez Spotify Web API (wymaga Spotify Premium).
Rusza ten sam suwak, ktory widac w aplikacji Spotify (w przeciwienstwie do miksera Windowsa).

Jednorazowo:
  1. developer.spotify.com/dashboard -> Create app, Redirect URI: http://127.0.0.1:8080/spotify/callback
     (zaznacz "Web API"), skopiuj Client ID.
  2. Deck -> Ustawienia -> Muzyka i glosnosc -> wklej Client ID -> Polacz ze Spotify.
Logowanie PKCE: bez sekretu aplikacji. Tokeny leza w spotify_token.json obok config.json (nie w gicie).
"""
import base64
import hashlib
import json
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
TOKEN_PATH = ROOT / "spotify_token.json"
SCOPES = "user-read-playback-state user-modify-playback-state"
API = "https://api.spotify.com/v1"

_lock = threading.Lock()
_pending = {}            # state -> (verifier, client_id, redirect_uri) dla trwajacego logowania
_cache = {"level": None, "t": 0.0, "busy": False}
_want = {"level": None}  # ostatnia wartosc z suwaka, ktora czeka na wyslanie
_send_ev = threading.Event()


def redirect_uri(port):
    return f"http://127.0.0.1:{port}/spotify/callback"


def _load():
    try:
        return json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _save(tok):
    tmp = TOKEN_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(tok), encoding="utf-8")
    tmp.replace(TOKEN_PATH)


def connected():
    t = _load()
    return bool(t and t.get("refresh_token"))


def disconnect():
    try:
        TOKEN_PATH.unlink()
    except OSError:
        pass
    _cache.update(level=None, t=0.0)


def login_url(client_id, port):
    """Adres strony logowania Spotify (PKCE)."""
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    with _lock:
        _pending.clear()
        _pending[state] = (verifier, client_id, redirect_uri(port))
    q = urllib.parse.urlencode({"client_id": client_id, "response_type": "code", "redirect_uri": redirect_uri(port),
                                "code_challenge_method": "S256", "code_challenge": challenge,
                                "scope": SCOPES, "state": state})
    return "https://accounts.spotify.com/authorize?" + q


def _token_request(form):
    req = urllib.request.Request("https://accounts.spotify.com/api/token", data=urllib.parse.urlencode(form).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=8) as r:
        return json.loads(r.read())


def finish_login(state, code):
    """Wymiana kodu z /spotify/callback na tokeny. Zwraca None albo opis bledu."""
    with _lock:
        p = _pending.pop(state, None)
    if not p:
        return "Logowanie wygaslo albo zly adres. Sprobuj jeszcze raz z ustawien."
    verifier, client_id, uri = p
    try:
        d = _token_request({"grant_type": "authorization_code", "code": code, "redirect_uri": uri,
                            "client_id": client_id, "code_verifier": verifier})
    except (urllib.error.URLError, ValueError) as e:
        return f"Spotify odrzucil logowanie: {e}"
    _save({"client_id": client_id, "access_token": d["access_token"], "refresh_token": d["refresh_token"],
           "expires_at": time.time() + d.get("expires_in", 3600) - 60})
    _cache["t"] = 0.0
    return None


def _access_token():
    t = _load()
    if not t or not t.get("refresh_token"):
        return None
    if time.time() < t.get("expires_at", 0):
        return t["access_token"]
    try:
        d = _token_request({"grant_type": "refresh_token", "refresh_token": t["refresh_token"], "client_id": t["client_id"]})
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):
            disconnect()     # token cofniety w Spotify: trzeba sie zalogowac od nowa
        return None
    except (urllib.error.URLError, ValueError, OSError):
        return None
    t.update(access_token=d["access_token"], expires_at=time.time() + d.get("expires_in", 3600) - 60)
    if d.get("refresh_token"):
        t["refresh_token"] = d["refresh_token"]
    _save(t)
    return t["access_token"]


def _call(method, path):
    tok = _access_token()
    if not tok:
        return None, None
    req = urllib.request.Request(API + path, method=method, headers={"Authorization": "Bearer " + tok},
                                 data=b"" if method == "PUT" else None)
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except (urllib.error.URLError, ValueError, OSError):
        return None, None


def _refresh():
    """Odczyt glosnosci w tle (zeby /poll nie czekal na internet)."""
    try:
        code, d = _call("GET", "/me/player")
        if _want["level"] is None and code is not None:   # nie nadpisuj, gdy wlasnie przesuwasz suwak
            dev = (d or {}).get("device") or {}
            _cache["level"] = dev.get("volume_percent") if code == 200 else None
        _cache["t"] = time.time()
    finally:
        _cache["busy"] = False


def _sender():
    """Wysyla tylko ostatnia pozycje suwaka (przesuwanie palcem nie zasypuje Spotify zapytaniami)."""
    while True:
        _send_ev.wait()
        _send_ev.clear()
        v = _want["level"]
        if v is None:
            continue
        _call("PUT", f"/me/player/volume?volume_percent={v}")
        time.sleep(0.25)
        if _want["level"] == v:
            _want["level"] = None
            _cache["t"] = time.time()


threading.Thread(target=_sender, daemon=True).start()


def glosnosc(level=None, step=None):
    """Glosnosc Spotify 0-100 albo None (Spotify nic nie gra / nie polaczono). Ustawia, gdy podano level/step."""
    if level is not None or step is not None:
        base = _cache["level"] if _cache["level"] is not None else 50
        v = int(max(0, min(100, round(float(level) if level is not None else base + step))))
        _cache["level"] = v
        _want["level"] = v
        _send_ev.set()
        return v
    if time.time() - _cache["t"] > 1.5 and not _cache["busy"]:
        _cache["busy"] = True
        threading.Thread(target=_refresh, daemon=True).start()
    return _cache["level"]
