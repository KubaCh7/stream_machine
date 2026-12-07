"""
Prototyp: jak zmiescic wiecej aplikacji na decku.
Bierze prawdziwy web/index.html, podstawia udawany komputer (bez serwera) i 21 apek,
dodaje przelacznik wariantow. Wynik: prototypy/wiecej-apek.html

Uruchom: python prototypy/zbuduj_wiecej_apek.py
"""
import json
from pathlib import Path

TU = Path(__file__).resolve().parent
src = (TU.parent / "web" / "index.html").read_text(encoding="utf-8")

# Sciezki wzgledem prototypu (dziala z pliku i z prostego serwera)
src = src.replace('<link rel="manifest" href="/manifest.json">\n', "")
src = src.replace('"/fonts/', '"../web/fonts/').replace("'/icons/'", "'ikony/'").replace("'/favicons/'", "'ikony/'")

BTN = [
    ("media", "Poprzedni", "prev", "#30d158", ""), ("media", "Play / Pauza", "play_pause", "#30d158", ""),
    ("media", "Następny", "next", "#30d158", ""), ("media", "Ciszej", "vol_down", "#0a84ff", ""),
    ("media", "Głośniej", "vol_up", "#0a84ff", ""), ("media", "Wycisz PC", "mute", "#ff453a", "pcmute"),
    ("akcje", "Mikrofon", "mic", "#5865f2", "mic"), ("akcje", "Deafen", "headphones", "#5865f2", "deaf"),
    ("akcje", "Pulpit", "desktop", "#64d2ff", ""), ("akcje", "Zakończ", "endtask", "#ff453a", ""),
    ("wlasne", "Youtube", "fav:d7e222c8d7ba.png", "#fb542b", ""), ("wlasne", "MOZA Pit House", "app:moza-pit-house", "#64748b", ""),
    ("wlasne", "BeamNG.drive", "app:beamng-drive", "#64748b", ""), ("wlasne", "Pusty", "plus", "#64748b", ""),
]
APKI = [("Spotify", "spotify"), ("Discord", "discord"), ("Steam", "steam"), ("Brave", "brave"), ("Claude", "claude"),
        ("VS Code", "vscode"), ("Claude + Code", ["app:claude", "app:vscode"]), ("OBS Studio", "obs-studio"),
        ("Assetto Corsa", "assetto-corsa"), ("AC EVO", "assetto-corsa-evo"), ("Le Mans Ultimate", "le-mans-ultimate"),
        ("Epic Games", "epic-games-launcher"), ("Cyberpunk 2077", "cyberpunk-2077"), ("Minecraft", "minecraft-launcher"),
        ("Lunar Client", "lunar-client"), ("Canva", "canva"), ("Photoshop", "adobe-photoshop-2027"),
        ("Edge", "microsoft-edge"), ("Bambu Studio", "bambu-studio"), ("G HUB", "lghub"), ("Proton VPN", "proton-vpn")]
buttons = []
for g, label, icon, color, state in BTN:
    a = "endtask" if icon == "endtask" else "url" if label == "Youtube" else "empty" if label == "Pusty" \
        else "open" if icon.startswith("app:") else "key"
    buttons.append({"group": g, "label": label, "icon": icon, "color": color, "state": state, "action": a,
                    "double": icon == "endtask", "repeat": icon in ("vol_up", "vol_down"),
                    **({"url": "https://youtube.com", "private": False} if a == "url" else {})})
for label, icon in APKI:
    buttons.append({"group": "apki", "label": label, "icon": icon if isinstance(icon, list) else "app:" + icon,
                    "color": "#64748b", "state": "", "action": "open", "double": False, "repeat": False})
CFG = {"columns_landscape": 7, "columns_portrait": 3, "flash": True, "flash_unmute": False, "buttons": buttons}

STUB = """<script>
// PROTOTYP: udawany komputer. Nic nie jest wysylane, przyciski tylko blyskaja.
window.PROTO_CFG = %s;
(function () {
  var st = { mic: false, deaf: false, pcmute: false };
  var J = function (d) { return new Response(JSON.stringify(d), { status: 200, headers: { 'Content-Type': 'application/json' } }); };
  window.fetch = function (u) {
    u = String(u);
    if (u.indexOf('/config') === 0) return Promise.resolve(J(PROTO_CFG));
    if (u.indexOf('/poll') === 0) return Promise.resolve(J({ state: st, web: 'proto', config: 1 }));
    if (u.indexOf('/state') === 0) return Promise.resolve(J(st));
    if (u.indexOf('/press/') === 0) {
      var b = PROTO_CFG.buttons[+u.split('/')[2]];
      if (b && b.state) { st[b.state] = !st[b.state]; if (b.state === 'deaf') st.mic = st.deaf; }
      return new Promise(function (r) { setTimeout(function () { r(J({ ok: true, state: st })); }, 50); });
    }
    if (u.indexOf('/apps') === 0) return Promise.resolve(J({ apps: [] }));
    return Promise.resolve(J({ ok: true }));
  };
})();
</script>
""" % json.dumps(CFG, ensure_ascii=False)
src = src.replace("<script>", STUB + "<script>", 1)

PROTO = (TU / "wiecej_apek_wariant.js").read_text(encoding="utf-8")
PROTO_CSS = (TU / "wiecej_apek_wariant.css").read_text(encoding="utf-8")
src = src.replace("</style>", PROTO_CSS + "</style>", 1)
i = src.rindex("</body>")
src = src[:i] + "<script>\n" + PROTO + "\n</script>\n" + src[i:]
src = src.replace("<title>Deck</title>", "<title>Deck – prototyp: więcej aplikacji</title>")
(TU / "wiecej-apek.html").write_text(src, encoding="utf-8", newline="\n")
print("zapisano", TU / "wiecej-apek.html")
