"""자동 업데이트.

1) 켤 때(몇 초 뒤) 깃허브의 최신 릴리스를 확인
2) 새 버전이면 백그라운드로 내려받아 %APPDATA%/soundwave/update/<버전>/app 에 풀어 둠
3) 종료할 때 교체 스크립트를 띄워 설치 폴더를 새 파일로 바꿈
   (트레이에 둔 채 PC를 꺼서 적용 못 했으면 다음에 켤 때 바로 적용하고 다시 시작)
설치판(exe)에서만 동작. 파이썬으로 직접 실행할 때는 확인만 한다.
"""
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .config import APP_NAME, APP_VERSION, GITHUB_REPO, data_dir

ASSET_NAME = f"{APP_NAME}-win64.zip"
EXE_NAME = f"{APP_NAME}.exe"


def parse_version(s):
    nums = re.findall(r"\d+", s or "")
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - len(nums[:3]))


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def install_dir() -> Path:
    return Path(sys.executable).resolve().parent


def update_root() -> Path:
    return data_dir() / "update"


def _ready_marker(vdir: Path) -> Path:
    return vdir / "ready.json"


def pending_update():
    """이미 내려받아 둔, 지금보다 새 버전 (없으면 None)."""
    root = update_root()
    if not root.is_dir():
        return None
    best = None
    for vdir in root.iterdir():
        m = _ready_marker(vdir)
        if not m.exists() or (vdir / "failed").exists():
            continue
        try:
            info = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if parse_version(info.get("version")) > parse_version(APP_VERSION) and (vdir / "app" / EXE_NAME).exists():
            if best is None or parse_version(info["version"]) > parse_version(best["version"]):
                info["dir"] = str(vdir)
                best = info
    return best


def cleanup_old():
    root = update_root()
    if not root.is_dir():
        return
    for vdir in root.iterdir():
        if parse_version(vdir.name) <= parse_version(APP_VERSION):
            shutil.rmtree(vdir, ignore_errors=True)


def _ssl_ctx():
    ctx = ssl.create_default_context()
    try:
        ctx.load_default_certs()
    except Exception:
        pass
    return ctx


def _get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx())


class UpdateChecker(QThread):
    # kind: none / ready / error / downloading, 정보 dict
    result = Signal(str, object)

    def __init__(self, download=True, parent=None):
        super().__init__(parent)
        self.download = download

    def run(self):
        try:
            with _get(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest") as r:
                rel = json.loads(r.read().decode("utf-8"))
        except Exception as e:
            self.result.emit("error", {"message": f"업데이트 확인 실패: {e}"})
            return
        tag = rel.get("tag_name", "")
        info = {"version": tag.lstrip("v"), "notes": rel.get("body") or "", "url": rel.get("html_url", "")}
        if parse_version(tag) <= parse_version(APP_VERSION):
            self.result.emit("none", info)
            return
        if not self.download or not is_frozen():
            self.result.emit("available", info)
            return
        pend = pending_update()
        if pend and parse_version(pend["version"]) >= parse_version(tag):
            self.result.emit("ready", pend)
            return
        asset = next((a for a in rel.get("assets", []) if a.get("name") == ASSET_NAME), None)
        if asset is None:
            self.result.emit("error", {"message": "릴리스에 설치 파일이 아직 없습니다 (빌드 중일 수 있음)"})
            return
        vdir = update_root() / info["version"]
        shutil.rmtree(vdir, ignore_errors=True)
        vdir.mkdir(parents=True, exist_ok=True)
        zpath = vdir / ASSET_NAME
        try:
            self.result.emit("downloading", info)
            with _get(asset["browser_download_url"], timeout=60) as r, open(zpath, "wb") as f:
                shutil.copyfileobj(r, f, 1024 * 1024)
            with zipfile.ZipFile(zpath) as z:
                z.extractall(vdir / "app")
            zpath.unlink(missing_ok=True)
            app = vdir / "app"
            # 압축 안에 폴더가 한 겹 더 있으면 끌어올림
            if not (app / EXE_NAME).exists():
                subs = [p for p in app.iterdir() if p.is_dir() and (p / EXE_NAME).exists()]
                if subs:
                    inner = subs[0]
                    tmp = vdir / "_inner"
                    inner.rename(tmp)
                    shutil.rmtree(app)
                    tmp.rename(app)
            if not (app / EXE_NAME).exists():
                raise RuntimeError("압축 파일에 실행 파일이 없습니다")
            _ready_marker(vdir).write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            shutil.rmtree(vdir, ignore_errors=True)
            self.result.emit("error", {"message": f"업데이트 내려받기 실패: {e}"})
            return
        info["dir"] = str(vdir)
        self.result.emit("ready", info)


def launch_installer(info, restart: bool, args=None) -> bool:
    """이 프로세스가 끝나기를 기다렸다가 설치 폴더를 새 파일로 바꾸는 스크립트를 띄운다."""
    if sys.platform != "win32" or not is_frozen():
        return False
    src = Path(info["dir"]) / "app"
    dst = install_dir()
    if not (src / EXE_NAME).exists():
        return False
    pid = os.getpid()
    exe = dst / EXE_NAME
    extra = " ".join(f'"{a}"' for a in (args or []))
    lines = [
        "@echo off",
        ":wait",
        f'tasklist /FI "PID eq {pid}" /NH 2>nul | find /I "{EXE_NAME}" >nul && (ping -n 2 127.0.0.1 >nul & goto wait)',
        f'robocopy "{src}" "{dst}" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP >nul',
        f'if %ERRORLEVEL% GEQ 8 (echo fail> "{info["dir"]}\\failed" & start "" "{exe}" & goto end)',
        f'rmdir /s /q "{info["dir"]}"',
    ]
    if restart:
        lines.append(f'start "" "{exe}" {extra}')
    lines += [":end", '(goto) 2>nul & del "%~f0"']
    bat = Path(tempfile.gettempdir()) / f"{APP_NAME}-update-{pid}.bat"
    try:
        bat.write_text("\r\n".join(lines) + "\r\n", encoding="mbcs")
    except LookupError:
        bat.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP (자식 창 깜빡임 없음)
    try:
        subprocess.Popen(["cmd.exe", "/c", str(bat)], creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True
