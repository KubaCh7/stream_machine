"""
Aplikacje z komputera dla okna ustawien: lista, ikona i okno "wybierz plik".
Windows: lista z menu Start (Get-StartApps), ikona przez powloke Windowsa.
macOS: lista z folderu Programy, ikona z pliku .icns (sips).
"""
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
NO_WINDOW = 0x08000000 if WIN else 0

# Rzeczy z menu Start, ktore nie sa aplikacjami (instrukcje, strony, odinstalowanie)
SMIECI_ID = re.compile(r"^https?:|\.(chm|html?|txt|pdf|url|rtf|md)$", re.I)
SMIECI_NAZWA = re.compile(r"uninstall|odinstaluj|readme|release notes|documentation|dokumentacja", re.I)


# ---------------------------------------------------------------- lista

def lista():
    """[{id, name}] posortowane po nazwie."""
    if WIN:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                            "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                           capture_output=True, timeout=40, creationflags=NO_WINDOW)
        dane = json.loads(r.stdout.decode("utf-8") or "[]")
        if isinstance(dane, dict):
            dane = [dane]
        out = [{"id": d["AppID"], "name": d["Name"]} for d in dane
               if d.get("AppID") and d.get("Name") and not SMIECI_ID.search(d["AppID"]) and not SMIECI_NAZWA.search(d["Name"])]
    elif MAC:
        out = []
        for d in (Path("/Applications"), Path("/Applications/Utilities"), Path("/System/Applications"),
                  Path("/System/Applications/Utilities"), Path.home() / "Applications"):
            if d.is_dir():
                out += [{"id": str(p), "name": p.stem} for p in d.glob("*.app")]
    else:
        out = []
    return sorted(out, key=lambda a: a["name"].lower())


def cel(app_id):
    """Co wpisac do przycisku (akcja "open"), zeby otworzyl te aplikacje."""
    if WIN and not os.path.isabs(app_id):
        return {"target": "shell:AppsFolder\\" + app_id}        # tak jak w menu Start: dziala dla kazdej apki
    if MAC:
        return {"target": app_id, "target_mac": app_id}         # open -a /Applications/X.app
    return {"target": app_id}                                     # plik wybrany z dysku


# ---------------------------------------------------------------- okno "inny program"

PICK_PS = r"""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false; StartPosition='CenterScreen'; Width=1; Height=1; Opacity=0}
$f.Show(); $f.Activate()
$d = New-Object Windows.Forms.OpenFileDialog -Property @{Title='Wybierz program dla przycisku'; Filter='Programy i skróty (*.exe;*.lnk;*.bat;*.url)|*.exe;*.lnk;*.bat;*.url|Wszystkie pliki|*.*'; InitialDirectory=$env:ProgramFiles; DereferenceLinks=$false}
$ok = $d.ShowDialog($f)
$f.Close()
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($ok -eq 'OK') { $d.FileName }
"""


def wybierz_plik():
    """Okno systemowe do wybrania programu. Zwraca {id, name} albo None (anulowane)."""
    if WIN:
        r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", "-"], input=PICK_PS.encode("utf-8"),
                           capture_output=True, creationflags=NO_WINDOW)
        p = r.stdout.decode("utf-8", "replace").strip().splitlines()
    elif MAC:
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose file of type {"com.apple.application-bundle"} '
                            'default location (path to applications folder) with prompt "Wybierz aplikacje dla przycisku")'],
                           capture_output=True, text=True)
        p = r.stdout.strip().splitlines()
    else:
        p = []
    if not p or not os.path.exists(p[-1]):
        return None
    sciezka = p[-1].rstrip("/")
    return {"id": sciezka, "name": Path(sciezka).stem}


# ---------------------------------------------------------------- ikona

ICON_PS = r"""
param([string]$Id, [string]$Out)
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System; using System.Runtime.InteropServices; using System.Drawing; using System.Drawing.Imaging;
public static class DeckIcon {
  [ComImport, Guid("bcc18b79-ba16-442f-80c4-8a59c30c463b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItemImageFactory { [PreserveSig] int GetImage(SIZE size, int flags, out IntPtr phbm); }
  [StructLayout(LayoutKind.Sequential)] struct SIZE { public int cx, cy; }
  [StructLayout(LayoutKind.Sequential)] struct BITMAP { public int bmType, bmWidth, bmHeight, bmWidthBytes; public short bmPlanes, bmBitsPixel; public IntPtr bmBits; }
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHCreateItemFromParsingName(string path, IntPtr pbc, [MarshalAs(UnmanagedType.LPStruct)] Guid riid, [MarshalAs(UnmanagedType.Interface)] out IShellItemImageFactory ppv);
  [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr h);
  [DllImport("gdi32.dll")] static extern int GetObject(IntPtr h, int c, ref BITMAP b);
  static Bitmap Get(IShellItemImageFactory f, int size) {
    SIZE s; s.cx = size; s.cy = size; IntPtr hb;
    int hr = f.GetImage(s, 0x4, out hb);   // tylko ikona, bez miniatury
    if (hr != 0) throw new Exception("GetImage " + hr);
    try {
      BITMAP bm = new BITMAP(); GetObject(hb, Marshal.SizeOf(typeof(BITMAP)), ref bm);
      using (var tmp = new Bitmap(bm.bmWidth, bm.bmHeight, bm.bmWidthBytes, PixelFormat.Format32bppPArgb, bm.bmBits)) {
        var o = new Bitmap(tmp); o.RotateFlip(RotateFlipType.RotateNoneFlipY); return o;
      }
    } finally { DeleteObject(hb); }
  }
  // Szerokosc tego, co rozni sie od tla w rogu (mala ikona w duzej ramce ma mala szerokosc)
  static int Width(Bitmap b) {
    Color c = b.GetPixel(12, 12); int min = b.Width, max = -1;   // bez samej krawedzi (ramka ma szara linie)
    for (int y = 12; y < b.Height - 12; y += 2) for (int x = 12; x < b.Width - 12; x += 2) {
      Color p = b.GetPixel(x, y);
      if (Math.Abs(p.A - c.A) + Math.Abs(p.R - c.R) + Math.Abs(p.G - c.G) + Math.Abs(p.B - c.B) > 60) { if (x < min) min = x; if (x > max) max = x; }
    }
    return max - min;
  }
  public static void Save(string path, string outPath) {
    IShellItemImageFactory f;
    SHCreateItemFromParsingName(path, IntPtr.Zero, typeof(IShellItemImageFactory).GUID, out f);
    Bitmap b = Get(f, 256);
    if (Width(b) < 110) { b.Dispose(); b = Get(f, 96); }   // gra/program ma tylko mala ikone: bez bialej ramki
    using (b) b.Save(outPath, ImageFormat.Png);
  }
}
'@
[DeckIcon]::Save($Id, $Out)
"""


def nazwa_pliku(name):
    """Nazwa ikony z nazwy apki: "Adobe Photoshop 2027" -> adobe-photoshop-2027."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:32].strip("-")
    return s or "apka"


def ikona(app_id, name, folder):
    """Zapisuje ikone apki do folder/<nazwa>.png i zwraca <nazwa>, albo None.
    Jesli taka ikona juz jest (np. wbudowana spotify.png), zostaje ta, ktora jest."""
    n = nazwa_pliku(name)
    plik = Path(folder) / f"{n}.png"
    if plik.is_file():
        return n
    tmp = Path(tempfile.gettempdir()) / f"deck-ikona-{os.getpid()}.png"
    try:
        if WIN:
            ps = Path(tempfile.gettempdir()) / "deck-ikona.ps1"
            ps.write_text(ICON_PS, encoding="utf-8-sig")
            zrodlo = app_id if os.path.isabs(app_id) else "shell:AppsFolder\\" + app_id
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps),
                            "-Id", zrodlo, "-Out", str(tmp)], capture_output=True, timeout=40, creationflags=NO_WINDOW)
        elif MAC:
            res = Path(app_id) / "Contents" / "Resources"
            with open(Path(app_id) / "Contents" / "Info.plist", "rb") as f:
                icns = plistlib.load(f).get("CFBundleIconFile") or ""
            icns = res / (icns if icns.endswith(".icns") else icns + ".icns")
            if icns.is_file():
                subprocess.run(["sips", "-s", "format", "png", "-Z", "256", str(icns), "--out", str(tmp)], capture_output=True, timeout=40)
        if tmp.is_file() and tmp.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n":
            tmp.replace(plik)
            return n
    except (OSError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        pass
    finally:
        tmp.unlink(missing_ok=True)
    return None
