"""설정 파일·데이터 폴더 관리."""
import copy
import json
import os
import shutil
import sys
from pathlib import Path

APP_NAME = "soundwave"
APP_VERSION = "1.3.0"
GITHUB_REPO = "hyean-dev/soundwave"
OLD_APP_NAME = "soundbox"

AUDIO_EXTS = {
    ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".mp4", ".aac", ".alac",
    ".wav", ".wave", ".aif", ".aiff", ".wma", ".ape", ".wv", ".mpc", ".tta",
    ".dsf", ".dff", ".mka", ".ac3", ".dts",
}

ORDERS = [
    ("default", "기본"),
    ("repeat_playlist", "반복 (재생목록)"),
    ("repeat_track", "반복 (곡)"),
    ("shuffle", "셔플 (곡)"),
    ("random", "무작위"),
]


def data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", str(Path.home())))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    d = base / APP_NAME
    if not d.exists():
        old = base / OLD_APP_NAME          # 예전 이름(soundbox) 설정·재생목록·라이브러리 이어받기
        if old.is_dir():
            try:
                shutil.copytree(old, d)
            except OSError:
                pass
    d.mkdir(parents=True, exist_ok=True)
    return d


def resource_path(rel: str) -> Path:
    """PyInstaller로 묶었을 때도 assets 폴더를 찾는다."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


DEFAULTS = {
    "volume": 80,
    "muted": False,
    "order": "default",
    "output_device": "",          # 빈 값 = 시스템 기본 장치
    "exclusive": False,           # WASAPI 독점 모드
    "rg_mode": "off",             # off / track / album
    "rg_preamp": 0.0,
    "rg_clip_prevent": True,
    "library_folders": [],
    "scan_on_start": True,
    "library_view": 0,
    "show_library": True,
    "follow_playback": True,
    "minimize_to_tray": False,
    "close_to_tray": True,
    "notify_on_track": True,
    "media_keys": True,
    "always_on_top": False,
    "auto_update": True,
    "lyrics_online": True,
    "lyrics_font_size": 12,
    "main_state": "",
    "hotkeys_local": {},          # 비어 있는 항목은 기본값 사용
    "hotkeys_global": {},
    "hidden_columns": ["date", "bitrate"],
    "header_state": "",
    "window_geometry": "",
    "splitter_state": "",
}


class Settings(dict):
    def __init__(self):
        super().__init__(copy.deepcopy(DEFAULTS))
        self.path = data_dir() / "settings.json"
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for k, v in saved.items():
                self[k] = v
        except (OSError, ValueError):
            pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(self), f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
