"""soundwave/config.py 의 APP_VERSION 출력."""
import re
from pathlib import Path

src = (Path(__file__).resolve().parent.parent / "soundwave" / "config.py").read_text(encoding="utf-8")
print(re.search(r'APP_VERSION = "([^"]+)"', src).group(1))
