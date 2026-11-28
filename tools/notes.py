"""CHANGELOG.md 에서 현재 버전 절만 뽑아 릴리스 노트로 출력."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
ver = re.search(r'APP_VERSION = "([^"]+)"', (root / "soundwave" / "config.py").read_text(encoding="utf-8")).group(1)
text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
out, on = [], False
for line in text.splitlines():
    if line.startswith("## "):
        if on:
            break
        on = line[3:].startswith(ver)
        continue
    if on:
        out.append(line)
sys.stdout.reconfigure(encoding="utf-8")
print("\n".join(out).strip() or f"soundwave {ver}")
