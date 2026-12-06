"""
Obudowa-stojak na Redmi 9C do stream decka (telefon w poziomie), pod drukarke Bambu Lab (P2S).

- Telefon wsuwa sie od gory (gorna krawedz otwarta -> przyciski glosnosci/zasilania wolne,
  wkladaj telefon przyciskami do gory). U gory skosy prowadzace.
- Dolna warga i ramki po bokach trzymaja telefon za ramke ekranu (nie zaslaniaja wyswietlacza).
- Prawy bok: wyciecie na wtyczke USB-C otwarte do przodu (26 mm) -> zmiesci sie gruba / katowa wtyczka.
- Lewy bok pelny (wyciecie na mini-jack wylaczone: JACK = False).
- Tyl pelny i zamkniety; od srodka plytkie wglebienie pod wystajacy aparat.
- Caly korpus to JEDNA wypukla bryla (obudowa + klin + podstawa): zadnych szczelin ani cienkich
  paskow w narozach, ktorych slicer nie umie wydrukowac.
- Podstawa: zaokraglona, faza 0.5 mm przy stole, gniazda na gumowe nozki 10 mm.

Uruchom:  python obudowa.py   ->  obudowa.3mf, obudowa.stl, podglad_obudowa.html
Potem:    python bambu_p2s.py ->  obudowa_P2S.gcode.3mf (pociete pod P2S)
"""
import json
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import CrossSection, JoinType, Manifold

# ---------------- PARAMETRY (mm, stopnie) ----------------
L, W, T = 164.9, 77.07, 9.0     # Redmi 9C: dlugosc, szerokosc, grubosc
R_TEL = 8.5                     # promien naroznikow telefonu
LUZ_XY = 0.5                    # luz z kazdej strony (dlugosc/szerokosc)
LUZ_Z = 0.8                     # luz na grubosc (w etui: + grubosc etui)
KAT = 62                        # pochylenie od poziomu
SC_BOK = 3.0                    # grubosc scian na koncach (lewy/prawy bok)
SC_DOL = 3.0                    # grubosc dolnej sciany
SC_GORA = 2.5                   # tylna "listwa" u gory (gora otwarta z przodu)
TYL = 3.0                       # grubosc plecow
RAMKA = 2.0                     # grubosc przedniej ramki
NACHODZI_BOK = 4.0              # ile ramka na koncach zachodzi na telefon (ramka ekranu Redmi 9C ~5-9 mm)
NACHODZI_DOL = 3.0              # ile dolna warga zachodzi na telefon (ramka ~4 mm)
USB_SZER = 26.0                 # wyciecie na wtyczke USB-C (prawy bok)
JACK = False                    # wyciecie na mini-jack (lewy bok); False = pelny lewy bok
JACK_SZER = 10.0
APARAT = (3, 40, 40, 77.07)     # wglebienie pod aparat: x0, y0, x1, y1 od lewego-dolnego rogu telefonu (z zapasem)
APARAT_GL = 1.6                 # glebokosc wglebienia (plecy maja 3 mm)
STOPA_TYL = 12.0                # ile podstawa wystaje do tylu za obudowe (stabilnosc)
PODSTAWA_H = 3.0
FAZA_STOL = 0.5                 # faza przy stole przeciw "stopie slonia"
NOZKI_D, NOZKI_GL = 10.5, 1.2   # gniazda na gumowe nozki 10 mm (srednica, glebokosc)
NOZKI_ODST = 11.0               # odleglosc srodka nozki od krawedzi podstawy
SEG = 48
WTYCZKA = (40, 16, 11)          # tylko do podgladu
# -----------------------------------------------------------

Lp, Wp, Tp = L + 2 * LUZ_XY, W + 2 * LUZ_XY, T + LUZ_Z            # kieszen
Lo, Wo, Do = Lp + 2 * SC_BOK, Wp + SC_DOL + SC_GORA, TYL + Tp + RAMKA   # obudowa


def rrect(w, h, r):
    """Zaokraglony prostokat w (0..w, 0..h)."""
    r = min(r, w / 2 - 0.01, h / 2 - 0.01)
    return CrossSection.square((w - 2 * r, h - 2 * r)).translate((r, r)).offset(r, JoinType.Round, circular_segments=SEG)


def blok(x0, y0, z0, w, h, d, r=0.0):
    """Prostopadloscian (zaokraglony w XY) w ukladzie telefonu: X dlugosc, Y w gore skosu, Z do przodu."""
    cs = rrect(w, h, r) if r > 0 else CrossSection.square((w, h))
    return cs.extrude(d).translate((x0, y0, z0))


def obudowa_lokalnie():
    # Skorupa z faza na przedniej krawedzi (hull plecow i lekko mniejszego przodu) - bryla wypukla
    tyl = rrect(Lo, Wo, R_TEL + SC_BOK).extrude(0.01)
    srodek = rrect(Lo, Wo, R_TEL + SC_BOK).extrude(0.01).translate((0, 0, Do - 1.2))
    przod = rrect(Lo - 2.4, Wo - 2.4, R_TEL + SC_BOK - 1.2).translate((1.2, 1.2)).extrude(0.01).translate((0, 0, Do - 0.01))
    return Manifold.batch_hull([tyl, srodek, przod])


def wyciecia_lokalnie():
    px, py, pz = SC_BOK, SC_DOL, TYL
    kieszen = blok(px, py, pz, Lp, Wp + 40, Tp, R_TEL)                       # telefon (+ wsuwanie od gory)
    gora = blok(-5, py + Wp - 0.01, pz, Lo + 10, 40, 40)                     # gora otwarta z przodu
    okno = blok(px + LUZ_XY + NACHODZI_BOK, py + LUZ_XY + NACHODZI_DOL, pz + Tp - 0.5,
                Lp - 2 * (LUZ_XY + NACHODZI_BOK), Wp + 40, 20, 4)           # ekran
    cy = py + Wp / 2
    usb = blok(Lo - SC_BOK - 1, cy - USB_SZER / 2, pz + 1.0, SC_BOK + 3, USB_SZER, 40, 3)
    wyc = [kieszen, gora, okno, usb]
    if JACK:
        wyc.append(blok(-2, cy - JACK_SZER / 2, pz + 1.0, SC_BOK + 3, JACK_SZER, 40, 3))

    # Skosy prowadzace u gory kieszeni: wejscie szersze o 1.5 mm z przodu i z tylu, zwezajace sie na 7 mm
    gx0, gx1 = px - 1, px + Lp + 1
    top = py + Wp
    gora_pl = blok(gx0, top - 0.01, pz - 1.5, gx1 - gx0, 10, Tp + 3)        # az za krawedz (bez stopnia)
    dol_pl = blok(gx0, top - 7, pz, gx1 - gx0, 0.01, Tp)
    wyc.append(Manifold.batch_hull([gora_pl, dol_pl]))

    # Wglebienie pod aparat od srodka plecow (telefon nie kiwa sie na wystajacym aparacie)
    wyc.append(blok(px + LUZ_XY + APARAT[0], py + LUZ_XY + APARAT[1], TYL - APARAT_GL,
                    APARAT[2] - APARAT[0], min(APARAT[3], W) - APARAT[1] + LUZ_XY + 0.01, APARAT_GL + 0.1, 3))
    return wyc


def do_swiata(m, dz):
    return m.rotate((KAT, 0, 0)).translate((0, 0, dz))


def zbuduj():
    skorupa = obudowa_lokalnie()
    z_min = skorupa.rotate((KAT, 0, 0)).bounding_box()[2]
    dz = PODSTAWA_H - z_min
    skorupa_w = do_swiata(skorupa, dz)
    bx0, by0, bz0, bx1, by1, bz1 = skorupa_w.bounding_box()
    y_przod, y_tyl = by0, by1 + STOPA_TYL

    # Podstawa z zaokraglonymi naroznikami
    podstawa_cs = rrect(Lo, y_tyl - y_przod, 6)
    podstawa = podstawa_cs.extrude(PODSTAWA_H).translate((0, y_przod, 0))

    # JEDNA wypukla bryla: obudowa + klin + podstawa (bez szczelin i cienkich paskow w narozach)
    calosc = Manifold.batch_hull([skorupa_w, podstawa])
    for c in wyciecia_lokalnie():
        calosc = calosc - do_swiata(c, dz)
    calosc = calosc ^ Manifold.cube((Lo + 20, 400, 400)).translate((-10, -200, 0))   # nic ponizej stolu

    # Faza przy stole (bez "stopy slonia" na pierwszej warstwie)
    dol = podstawa_cs.offset(-FAZA_STOL, JoinType.Round, circular_segments=SEG).extrude(0.01).translate((0, y_przod, 0))
    gora_sl = podstawa_cs.extrude(400).translate((0, y_przod, FAZA_STOL))
    calosc = calosc ^ Manifold.batch_hull([dol, gora_sl])

    # Gniazda na gumowe nozki od spodu
    for fx in (NOZKI_ODST, Lo - NOZKI_ODST):
        for fy in (y_przod + NOZKI_ODST, y_tyl - NOZKI_ODST):
            calosc = calosc - Manifold.cylinder(NOZKI_GL + 0.01, NOZKI_D / 2, circular_segments=SEG).translate((fx, fy, -0.01))
    return calosc, dz


def cienkie_fragmenty(m, krok=0.2, prog_mm=0.45):
    """Kazda warstwa: ile powierzchni znika po 'otwarciu' promieniem prog/2 (paski ciensze niz ~prog_mm,
    ktorych dysza 0.4 nie wydrukuje). Zwraca najgorsza warstwe."""
    zmax = m.bounding_box()[5]
    r = prog_mm / 2
    najgorsze = (0.0, 0.0)
    z = krok / 2
    while z < zmax:
        cs = m.slice(z)
        a = cs.area()
        if a > 0:
            otw = cs.offset(-r, JoinType.Round, circular_segments=12).offset(r, JoinType.Round, circular_segments=12)
            strata = a - otw.area()
            if strata > najgorsze[1]:
                najgorsze = (z, strata)
        z += krok
    return najgorsze


def zapisz_3mf(mesh, path, nazwa="Obudowa Deck Redmi 9C"):
    """Minimalny 3MF (rdzen specyfikacji): Bambu Studio / Orca / Prusa otwieraja go bez problemu."""
    import zipfile
    v = "\n".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in mesh.vertices)
    t = "\n".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
    model = f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="pl-PL" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
<metadata name="Title">{nazwa}</metadata>
<resources><object id="1" name="{nazwa}" type="model"><mesh>
<vertices>
{v}
</vertices>
<triangles>
{t}
</triangles>
</mesh></object></resources>
<build><item objectid="1"/></build>
</model>'''
    ct = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>'''
    rels = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>'''
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)


def overhangi(mesh, prog=-0.72):
    """Pole powierzchni skierowanych w dol bardziej niz ~46 stopni (poza stolem) - wymagalyby podpor."""
    n = mesh.face_normals
    zc = mesh.triangles_center[:, 2]
    mask = (n[:, 2] < prog) & (zc > 1.5)        # ponizej 1.5 mm: gniazda nozek (male mostki, OK)
    return mesh.area_faces[mask].sum(), int(mask.sum())


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    m, dz = zbuduj()
    mm = m.to_mesh()
    mesh = trimesh.Trimesh(vertices=np.asarray(mm.vert_properties)[:, :3], faces=np.asarray(mm.tri_verts), process=True)
    mesh.export(here / "obudowa.stl")
    zapisz_3mf(mesh, here / "obudowa.3mf")

    ext = mesh.bounds[1] - mesh.bounds[0]
    print(f"obudowa: {ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm (dl x gleb x wys), objetosc {mesh.volume/1000:.1f} cm3")
    print(f"szczelna: {mesh.is_watertight}, poprawna bryla: {mesh.is_volume}, genus: {m.genus()}")
    print("miesci sie na P2S (256 mm):", bool((ext <= 256).all()))
    area, n = overhangi(mesh)
    print(f"nawisy >46 st. (bez gniazd nozek): {area:.0f} mm2")
    z, strata = cienkie_fragmenty(m)
    print(f"cienkie fragmenty (<0.45 mm): najgorsza warstwa z={z:.1f} mm, {strata:.2f} mm2")

    # Podglad: telefon w kieszeni (uklad telefonu -> swiat)
    a = np.radians(KAT)
    Rx = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    c_lok = np.array([SC_BOK + LUZ_XY + L / 2, SC_DOL + LUZ_XY + W / 2, TYL + T / 2 + 0.2])
    c_sw = Rx @ c_lok + np.array([0, 0, dz])
    data = {"tris": mesh.triangles.reshape(-1, 9).round(3).tolist(),
            "phone": {"size": [L, W, T], "center": c_sw.round(3).tolist(), "tilt": KAT},
            "plug": WTYCZKA, "width": float(Lo),
            "note": "Telefon wsuwasz od gory (przyciskami do gory). Prawy bok: wyciecie na gruba wtyczke USB-C otwarte do przodu."}
    tpl = (here / "podglad_szablon.html").read_text(encoding="utf-8")
    (here / "podglad_obudowa.html").write_text(tpl.replace("/*DANE*/null", json.dumps(data)), encoding="utf-8")
    print("zapisano: obudowa.3mf, obudowa.stl, podglad_obudowa.html")
