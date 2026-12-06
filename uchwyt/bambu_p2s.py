"""
Tnie obudowa.stl w Bambu Studio (z linii polecen) na profilach Bambu Lab P2S i zapisuje gotowy plik
do wyslania na drukarke: obudowa_P2S.gcode.3mf (+ obudowa_P2S.3mf do otwarcia/zmian w Bambu Studio).

Profile Bambu dziedzicza ustawienia ("inherits"); tryb CLI tego nie rozwija, wiec robimy to tutaj:
laczymy caly lancuch (od najogolniejszego do P2S) i dokladamy nasze ustawienia druku.

Uruchom:  python bambu_p2s.py   (najpierw python obudowa.py)
"""
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

BAMBU = Path(r"C:\Program Files\Bambu Studio")
PROFILE = BAMBU / "resources" / "profiles" / "BBL"
HERE = Path(__file__).resolve().parent
WORK = HERE / "_bambu_tmp"

DRUKARKA = "Bambu Lab P2S 0.4 nozzle"
PROCES = "0.20mm Standard @BBL P2S"
FILAMENT = "Bambu PLA Basic @BBL P2S"

# Nasze ustawienia druku (nadpisuja profil 0.20mm Standard)
USTAWIENIA_DRUKU = {
    "wall_loops": "3",                 # mocniejsze scianki (ramki wokol telefonu)
    "sparse_infill_density": "15%",
    "sparse_infill_pattern": "gyroid", # rowna wytrzymalosc we wszystkich kierunkach, cicho na P2S
    "enable_support": "0",             # model zaprojektowany bez podpor
    "top_shell_layers": "5",
    "bottom_shell_layers": "4",
    "seam_position": "back",           # szew z tylu klina, niewidoczny z przodu
    "curr_bed_type": "Textured PEI Plate",   # domyslna plyta P2S (stol 55 C dla PLA)
}


def index_profili(kat):
    idx = {}
    for f in (PROFILE / kat).rglob("*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and "name" in d:
            idx[d["name"]] = d
    return idx


META = {"name", "type", "from", "setting_id", "instantiation", "inherits", "include", "version"}


def rozwin(nazwa, idx):
    """Laczy lancuch inherits (rodzic najpierw) i dolaczane szablony "include"
    (np. prawdziwy G-code startowy P2S siedzi w osobnym pliku-szablonie)."""
    d = idx[nazwa]
    out = dict(rozwin(d["inherits"], idx)) if d.get("inherits") else {}
    for inc in d.get("include", []) or []:
        if inc not in idx:
            raise SystemExit(f"Brak szablonu profilu: {inc}")
        out.update({k: v for k, v in rozwin(inc, idx).items() if k not in META})
    out.update({k: v for k, v in d.items() if k not in ("inherits", "include")})
    return out


def przygotuj(kat, nazwa, extra=None):
    d = rozwin(nazwa, index_profili(kat))
    d.update(extra or {})
    d["inherits"] = ""
    d["from"] = "system"
    plik = WORK / f"{kat}.json"
    plik.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return plik, d


def main():
    stl = HERE / "obudowa.stl"
    if not stl.exists():
        sys.exit("Brak obudowa.stl - najpierw: python obudowa.py")
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir()
    m, md = przygotuj("machine", DRUKARKA)
    p, pd = przygotuj("process", PROCES, USTAWIENIA_DRUKU)
    f, fd = przygotuj("filament", FILAMENT)
    shutil.copy(stl, WORK / "obudowa.stl")

    def tnij(slice_, out_name):
        cmd = [str(BAMBU / "bambu-studio.exe"), "--orient", "0", "--arrange", "1",
               "--load-settings", f"{m};{p}", "--load-filaments", str(f),
               *(["--slice", slice_] if slice_ is not None else []),
               "--outputdir", str(WORK), "--export-3mf", out_name, str(WORK / "obudowa.stl")]
        r = subprocess.run(cmd, timeout=600)
        wynik = json.loads((WORK / "result.json").read_text(encoding="utf-8")) if (WORK / "result.json").exists() else {}
        if r.returncode not in (0, None) or wynik.get("return_code", 0) != 0:
            sys.exit(f"Bambu Studio zwrocilo blad: {r.returncode} {wynik.get('error_string')}")
        return wynik

    wynik = tnij("0", "obudowa_P2S.gcode.3mf")          # pociete, gotowe do wyslania
    shutil.copy(WORK / "obudowa_P2S.gcode.3mf", HERE / "obudowa_P2S.gcode.3mf")
    tnij(None, "obudowa_P2S.3mf")                        # projekt Bambu (model + ustawienia P2S), do otwarcia i zmian
    shutil.copy(WORK / "obudowa_P2S.3mf", HERE / "obudowa_P2S.3mf")

    # Kontrola: najwazniejsze ustawienia z wygenerowanego G-code
    with zipfile.ZipFile(HERE / "obudowa_P2S.gcode.3mf") as z:
        gname = next(n for n in z.namelist() if n.endswith(".gcode"))
        g = z.read(gname).decode("utf-8", "replace")
    klucze = ["printer_model", "nozzle_diameter", "filament_type", "filament_density", "nozzle_temperature ",
              "nozzle_temperature_initial_layer", "hot_plate_temp ", "textured_plate_temp ", "curr_bed_type",
              "layer_height", "wall_loops", "sparse_infill_density", "sparse_infill_pattern", "enable_support"]
    print("Bambu Studio:", wynik.get("error_string"))
    # Bezpiecznik: musi byc prawdziwy start P2S, nie ogolny kod innej drukarki
    ok_start = "P2S start gcode" in g and "M109 S205;" not in g
    print("  start G-code P2S:", "OK" if ok_start else "BLAD - nie drukuj tego pliku!")
    m = sorted({l.strip().split(";")[0].strip() for l in g.splitlines() if l.strip().startswith(("M190 S", "M140 S"))})
    print("  stol:", m)
    if not ok_start:
        sys.exit(1)
    shutil.rmtree(WORK, ignore_errors=True)   # pliki robocze niepotrzebne
    print("Gotowe: obudowa_P2S.gcode.3mf (pociete) i obudowa_P2S.3mf (projekt do otwarcia)")
    for line in g.splitlines():
        if line.startswith("; model printing time") or line.startswith("; total filament weight") or \
           any(line.startswith("; " + k) for k in klucze):
            print(" ", line[2:])


if __name__ == "__main__":
    main()
