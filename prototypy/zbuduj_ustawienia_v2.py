"""Prototyp nowych ustawien: wstawia ikony (GLYPHS) z web/index.html -> prototypy/ustawienia-v2.html"""
import json, re
from pathlib import Path
TU = Path(__file__).resolve().parent
html = (TU.parent / "web" / "index.html").read_text(encoding="utf-8")
g = {}
blok = re.search(r"const GLYPHS = \{(.*?)\n\};", html, re.S)
g.update(dict(re.findall(r"^\s*(\w+):\s*'([^']*)'", blok.group(1), re.M)))
g.update(dict(re.findall(r"^GLYPHS\.(\w+)\s*=\s*'([^']*)';", html, re.M)))
src = (TU / "ustawienia-v2.src.html").read_text(encoding="utf-8")
(TU / "ustawienia-v2.html").write_text(src.replace("/*GLYPHS*/", json.dumps(g)), encoding="utf-8", newline="\n")
print("ok", len(g), "ikon")
