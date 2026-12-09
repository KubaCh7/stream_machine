"""
Ustawienia decka: wspolna logika dla okna na komputerze (ustawienia.pyw, port 8091)
i dla telefonu (server.py pod adresem /ustawienia).

Bezpieczenstwo: okno zmienia tylko wyglad, kolejnosc i adresy stron. Akcje (klawisze, komendy)
biora sie z config.json na dysku; nowa aplikacja tylko z listy komputera (APP_OK).
"""
import base64
import hashlib
import re
import threading

import apki
import spotify_api

# Modul decka (server.py) - ustawia go ten, kto importuje panel (zeby nie bylo dwoch kopii server.py w pamieci)
deck = None

SYSTEM_ICONS = {"icon-192", "icon-512"}      # ikony samej apki decka, nie przyciskow


# ---------------------------------------------------------------- dane

def glyphs():
    """Ikony wbudowane (Phosphor) prosto z web/index.html, zeby byla jedna lista dla decka i ustawien."""
    html = (deck.WEB / "index.html").read_text(encoding="utf-8")
    out = {}
    blok = re.search(r"const GLYPHS = \{(.*?)\n\};", html, re.S)
    if blok:
        out.update(dict(re.findall(r"^\s*(\w+):\s*'([^']*)'", blok.group(1), re.M)))
    out.update(dict(re.findall(r"^GLYPHS\.(\w+)\s*=\s*'([^']*)';", html, re.M)))
    return out


def app_icons():
    return sorted(p.stem for p in (deck.WEB / "icons").glob("*.png") if p.stem not in SYSTEM_ICONS)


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
        return n.replace("-", "").replace("_", "").isalnum() and (deck.WEB / "icons" / f"{n}.png").is_file()
    if icon.startswith("fav:"):
        n = icon[4:]
        return "." in n and n.rsplit(".", 1)[0].isalnum() and n.rsplit(".", 1)[1] in deck.FAV_CTYPE \
            and (deck.FAV_DIR / n).is_file()
    return 0 < len(icon) <= 4 and "<" not in icon


def zbuduj(stare, items, gl):
    """Nowa lista przyciskow z tego, co przyslalo okno.
    Bezpieczenstwo: okno moze zmienic tylko wyglad (nazwa, ikona, kolor, grupa), kolejnosc i adresy wlasnych stron.
    Akcje (klawisze, programy, komendy) zawsze biora sie z config.json na dysku - nikt nie dopisze tu komendy.
    Wyjatek: nowa aplikacja, ale tylko z listy APP_OK (menu Start albo plik wybrany w oknie systemowym)."""
    if not isinstance(items, list) or len(items) > 80:
        raise ValueError("Zla lista przyciskow")
    out, uzyte = [], set()
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("Zly przycisk")
        ref = it.get("ref")
        if ref is None and it.get("app"):
            # nowa aplikacja: tylko taka, ktora program sam pokazal na liscie albo wybrales w oknie systemowym
            if it["app"] not in APP_OK:
                raise ValueError("Nieznana aplikacja. Wybierz ja jeszcze raz.")
            b = {"action": "open", **apki.cel(it["app"]), "mine": True}   # mine: mozna zmienic z telefonu
        elif ref is None:
            b = {"action": "empty"}                               # nowy przycisk: strona albo puste miejsce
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


# ---------------------------------------------------------------- API (to samo dla komputera i telefonu)

# Cofnij: poprzednie listy przyciskow trzymane tutaj (z pelnymi akcjami), nie w oknie
HISTORIA = []
# Aplikacje, ktore wolno dodac jako przycisk: id -> nazwa (z listy menu Start albo z okna "Inny program")
APP_OK = {}
APP_LOCK = threading.Lock()
KONFLIKT = "Przyciski zmienily sie w miedzyczasie (np. z telefonu). Wczytuje od nowa."


def baterie_lista(cfg):
    """Urzadzenia z bateria do zmiany nazwy: z decka (gdy to serwer decka) albo odczytane od razu (okno na komputerze)."""
    lista = getattr(deck, "BATTERY", [[]])[0]
    if not lista:
        try:
            import baterie
            lista = baterie.odczytaj()
        except Exception:
            lista = []
    nazwy = cfg.get("battery_names") or {}
    znane = {b["name"]: b for b in lista}
    for orig in nazwy:                      # urzadzenie wylaczone, ale ma juz nazwe - tez do edycji
        znane.setdefault(orig, {"name": orig, "kind": "other", "pct": None})
    return [{"orig": n, "name": nazwy.get(n, ""), "kind": b.get("kind"), "pct": b.get("pct")} for n, b in znane.items()]


def opcje(cfg):
    return {"flash": cfg.get("flash", True), "flash_unmute": cfg.get("flash_unmute", True),
            "app_rows": cfg.get("app_rows", 1),
            "columns_landscape": cfg.get("columns_landscape", 5), "columns_portrait": cfg.get("columns_portrait", 3),
            "volume_target": cfg.get("volume_target", "spotify"), "now_source": cfg.get("now_source", "spotify"),
            "ui_scale": cfg.get("ui_scale", 100), "lite": cfg.get("lite", "off"), "spotify_client_id": cfg.get("spotify_client_id", ""),
            "spotify_connected": spotify_api.connected(), "port": cfg.get("port", 8080),
            "auto_update": cfg.get("auto_update", True), "gestures": cfg.get("gestures", False),
            "gesture_volume": cfg.get("gesture_volume", "spotify"), "gesture_sens": cfg.get("gesture_sens", "normal"), "gesture_fist": cfg.get("gesture_fist", ""), "gesture_fist_url": cfg.get("gesture_fist_url", ""),
            "gesture_fist_private": cfg.get("gesture_fist_private", True), "vibrate": cfg.get("vibrate", True)}


def get(path):
    """GET /api/... -> (kod, obiekt) albo None, jesli to nie nasz adres."""
    if path == "/api/config":
        cfg = deck.load_config()
        return 200, {"version": mtime(), "buttons": cfg["buttons"], "glyphs": glyphs(), "undo": len(HISTORIA),
                     "options": opcje(cfg), "apps": app_icons(), "favs": fav_icons(), "pick": not TELEFON[0],
                     "batteries": baterie_lista(cfg)}
    return None


# Okno "Inny program z dysku" otwiera sie na komputerze, wiec z telefonu nie ma sensu (ustawia server.py)
TELEFON = [False]


def post(path, body):
    """POST /api/... -> (kod, obiekt) albo None. Bledy danych -> 400 z opisem."""
    if not isinstance(body, dict):
        return 400, {"error": "Zle dane"}
    try:
        if path == "/api/update":
            r = deck.aktualizuj()
            return (200 if r["ok"] else 400), ({"ok": True, "msg": r["msg"]} if r["ok"] else {"error": r["msg"]})
        if path == "/api/buttons":
            with deck.CONFIG_LOCK:
                if body.get("version") != mtime():
                    return 409, {"error": KONFLIKT}
                cfg = deck.load_config()
                nowe = zbuduj(cfg["buttons"], body.get("items"), glyphs())
                if nowe != cfg["buttons"]:
                    HISTORIA.append(cfg["buttons"]); del HISTORIA[:-80]
                    cfg["buttons"] = nowe
                    deck.save_config(cfg)
                return 200, {"ok": True, "version": mtime(), "buttons": cfg["buttons"], "undo": len(HISTORIA)}
        if path == "/api/undo":
            with deck.CONFIG_LOCK:
                if body.get("version") != mtime():
                    return 409, {"error": KONFLIKT}
                if not HISTORIA:
                    return 400, {"error": "Nie ma czego cofnac"}
                cfg = deck.load_config()
                cfg["buttons"] = HISTORIA.pop()
                deck.save_config(cfg)
                return 200, {"ok": True, "version": mtime(), "undo": len(HISTORIA)}
        if path == "/api/options":
            with deck.CONFIG_LOCK:
                cfg = deck.load_config()
                for k in ("flash", "flash_unmute", "auto_update", "gestures", "vibrate"):
                    if isinstance(body.get(k), bool):
                        cfg[k] = body[k]
                if body.get("now_source") in ("spotify", "wszystko"):
                    cfg["now_source"] = body["now_source"]
                if isinstance(body.get("gesture_fist_private"), bool):
                    cfg["gesture_fist_private"] = body["gesture_fist_private"]
                if isinstance(body.get("gesture_fist_url"), str):
                    u = body["gesture_fist_url"].strip()
                    if u:
                        try:
                            u = deck.normalize_url(u)     # tylko http/https
                        except ValueError as e:
                            return 400, {"error": str(e)}
                    cfg["gesture_fist_url"] = u
                if isinstance(body.get("gesture_fist"), str) and len(body["gesture_fist"]) <= 80:
                    cfg["gesture_fist"] = body["gesture_fist"]   # nazwa przycisku decka (apka/strona), "" = nic
                if body.get("gesture_sens") in ("low", "normal", "high"):
                    cfg["gesture_sens"] = body["gesture_sens"]
                if body.get("gesture_volume") in ("system", "spotify"):
                    cfg["gesture_volume"] = body["gesture_volume"]
                if body.get("volume_target") in ("system", "spotify"):
                    cfg["volume_target"] = body["volume_target"]
                bn = body.get("battery_names")
                if isinstance(bn, dict) and len(bn) <= 20:
                    cfg["battery_names"] = {str(k)[:60]: str(v).strip()[:24] for k, v in bn.items() if str(v).strip() and str(v).strip() != str(k)}
                cid = body.get("spotify_client_id")
                if isinstance(cid, str) and re.fullmatch(r"[0-9a-fA-F]{32}|", cid.strip()):
                    cfg["spotify_client_id"] = cid.strip()
                if body.get("spotify_disconnect") is True:
                    spotify_api.disconnect()
                if body.get("lite") in ("on", "off"):
                    cfg["lite"] = body["lite"]
                s = body.get("ui_scale")   # rozmiar calego decka na telefonie, w procentach
                if isinstance(s, int) and not isinstance(s, bool) and 60 <= s <= 160:
                    cfg["ui_scale"] = s
                r = body.get("app_rows")
                if isinstance(r, int) and not isinstance(r, bool) and 0 <= r <= 6:
                    cfg["app_rows"] = r
                for k, lo, hi in (("columns_landscape", 3, 10), ("columns_portrait", 2, 6)):   # kolumny na telefonie
                    v = body.get(k)
                    if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi:
                        cfg[k] = v
                deck.save_config(cfg)
                return 200, {"ok": True, "version": mtime()}
        if path == "/api/apps":
            lst = apki.lista()
            with APP_LOCK:
                APP_OK.update({a["id"]: a["name"] for a in lst})
            return 200, {"apps": lst}
        if path == "/api/pickapp":
            if TELEFON[0]:
                return 400, {"error": "Wybieranie pliku dziala tylko w oknie na komputerze"}
            a = apki.wybierz_plik()
            if a:
                with APP_LOCK:
                    APP_OK[a["id"]] = a["name"]
            return 200, {"app": a}
        if path == "/api/appicon":
            aid = body.get("id")
            if aid not in APP_OK:
                return 400, {"error": "Nieznana aplikacja"}
            n = apki.ikona(aid, APP_OK[aid], deck.WEB / "icons")
            return 200, {"icon": f"app:{n}" if n else None, "apps": app_icons()}
        if path == "/api/favicon":
            url = deck.normalize_url(body.get("url"))
            name = deck.fetch_favicon(url)
            return 200, {"icon": f"fav:{name}" if name else None, "favs": fav_icons()}
        if path == "/api/upload":
            # Obrazek z dysku: okno zmniejsza go do PNG 192x192, tu tylko sprawdzamy i zapisujemy
            data = base64.b64decode(str(body.get("png", "")).split(",", 1)[-1], validate=True)
            if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) > 500_000:
                return 400, {"error": "To nie jest obrazek PNG"}
            name = hashlib.sha1(data).hexdigest()[:12] + ".png"
            deck.FAV_DIR.mkdir(exist_ok=True)
            (deck.FAV_DIR / name).write_bytes(data)
            return 200, {"icon": f"fav:{name}", "favs": fav_icons()}
    except (ValueError, TypeError) as e:
        return 400, {"error": str(e)}
    return None
