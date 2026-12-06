// Uchwyt na Redmi 9C do stream decka (telefon w poziomie).
// Ten sam ksztalt co generuj.py / uchwyt.stl. Otworz w OpenSCAD, zmien parametry, F6, potem Eksport STL.
// Uchwyt jest wezszy niz telefon: konce telefonu wystaja, wiec gniazdo USB-C (gruba wtyczka) i przyciski sa wolne.
// Wydruk: na boku (profilem na stole), bez podpor.

/* [Telefon] */
telefon_grubosc = 9.0;   // Redmi 9C
luz = 1.5;               // w etui: grubosc etui x2 + 0.5

/* [Ksztalt] */
kat = 62;                // pochylenie oparcia od poziomu
szerokosc = 100;         // < 165 mm, zeby konce telefonu wystawaly
oparcie = 52;            // dlugosc oparcia po skosie
gr_oparcia = 5;
gr_siedziska = 5;
warga_h = 4.5;           // ile warga zachodzi na telefon (ramka Redmi 9C ~4 mm)
warga_gr = 3;
podstawa_h = 4;
podstawa_przod = 3;
podstawa_tyl = 15;
zaokraglenie = 1.0;      // max ~1.4: wieksze zje 3-mm warge (offset zaokragla tez wkleslosci)

T = telefon_grubosc + luz;
function uv(u, v) = [u * cos(kat) - v * sin(kat), u * sin(kat) + v * cos(kat)];

A0 = uv(-gr_siedziska, -gr_oparcia);
dy = podstawa_h - A0[1];
function s(p) = [p[0], p[1] + dy];
A = s(A0);
B = s(uv(oparcie, -gr_oparcia));
C = s(uv(oparcie, 0));
D = s(uv(0, 0));
E = s(uv(0, T));
F = s(uv(warga_h, T));
G = s(uv(warga_h, T + warga_gr));
H = s(uv(-gr_siedziska, T + warga_gr));
P = A + 0.45 * (B - A);
R = [B[0] + 5, podstawa_h];
xf = H[0] - podstawa_przod;
xb = B[0] + podstawa_tyl;

profil = [[xf, 0], [xb, 0], [xb, podstawa_h], R, P, B, C, D, E, F, G, H, [H[0], podstawa_h], [xf, podstawa_h]];

module zaokraglony(r) { offset(r = r) offset(delta = -2 * r) offset(r = r) children(); }

// X: szerokosc uchwytu, Y: do tylu, Z: w gore (tak jak uchwyt.stl)
rotate([90, 0, 90])
  linear_extrude(height = szerokosc)
    zaokraglony(zaokraglenie, $fn = 32) polygon(profil);
