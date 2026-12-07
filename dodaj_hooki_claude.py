"""Dopisuje do ~/.claude/settings.json hooki, ktore pokazuja stan Claude Code na decku
(pigulka "Claude pracuje / skonczyl" i pasek "czeka na zatwierdzenie").

Uruchom raz: python3 dodaj_hooki_claude.py   (Windows: python dodaj_hooki_claude.py)
Nic nie kasuje: dopisuje tylko brakujace hooki, a stary plik zapisuje obok jako settings.json.bak.
"""
import json
import shutil
import sys
from pathlib import Path

PLIK = Path.home() / ".claude" / "settings.json"
# macOS: date nie zna %N (milisekund), wiec bierzemy sekundy * 1000
CZAS = "$(date +%s%3N)" if sys.platform != "darwin" else "$(date +%s)000"

HOOKI = [("UserPromptSubmit", None, "working"), ("PostToolUse", None, "working"),
         ("PostToolUseFailure", None, "working"), ("PermissionRequest", None, "permission"),
         ("Notification", "permission_prompt|elicitation_dialog", "permission"),
         ("Notification", "idle_prompt", "idle"), ("PreToolUse", "AskUserQuestion|ExitPlanMode", "ask"),
         ("Stop", None, "stop"), ("StopFailure", None, "stop"), ("SessionEnd", None, "end")]


def komenda(stan, port=8080):
    return (f'curl -s -m 2 -X POST "http://127.0.0.1:{port}/claude?e={stan}&t={CZAS}" '
            f'-H "X-Deck-Claude: 1" --data-binary @- >/dev/null 2>&1 || true')


def main():
    cfg = {}
    if PLIK.exists():
        cfg = json.loads(PLIK.read_text(encoding="utf-8") or "{}")
        shutil.copy2(PLIK, PLIK.with_suffix(".json.bak"))
    hooks = cfg.setdefault("hooks", {})
    dodane = 0
    for zdarzenie, matcher, stan in HOOKI:
        lista = hooks.setdefault(zdarzenie, [])
        juz = any(f"/claude?e={stan}&" in h.get("command", "") and g.get("matcher") == matcher
                  for g in lista for h in g.get("hooks", []))
        if juz:
            continue
        wpis = {"hooks": [{"type": "command", "async": True, "timeout": 5, "command": komenda(stan)}]}
        if matcher:
            wpis = {"matcher": matcher, **wpis}
        lista.append(wpis)
        dodane += 1
    PLIK.parent.mkdir(parents=True, exist_ok=True)
    PLIK.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Gotowe: dodano {dodane} hookow ({PLIK}). Nowe rozmowy z Claude beda widoczne na decku.")


if __name__ == "__main__":
    main()
