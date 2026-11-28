"""윈도우 파일 연결 등록 (내 계정 HKCU, 관리자 권한 불필요).

윈도우 10/11은 프로그램이 스스로 기본 앱이 되는 것을 막아 두었다.
그래서 여기서는 "soundwave가 이 형식들을 열 수 있다"는 정보만 등록해
설정 › 기본 앱 목록과 '연결 프로그램'에 soundwave가 나오게 하고,
실제 기본 앱 지정은 설정 화면에서 사용자가 누른다.
"""
import os
import sys

from .config import APP_NAME, AUDIO_EXTS

PROGID = "soundwave.AudioFile"
PLAYLIST_PROGID = "soundwave.Playlist"
PLAYLIST_EXTS = [".m3u", ".m3u8"]
CAP_KEY = rf"Software\{APP_NAME}\Capabilities"


def available() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def register():
    """연결 정보를 등록한다. 실패해도 앱은 계속 동작한다. 성공하면 True."""
    if not available():
        return False
    import winreg
    exe = os.path.abspath(sys.executable)
    cmd = f'"{exe}" "%1"'
    icon = f'"{exe}",0'
    HK = winreg.HKEY_CURRENT_USER

    def setval(path, name, value):
        with winreg.CreateKeyEx(HK, path, 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)

    try:
        for progid, label in ((PROGID, "soundwave 오디오 파일"), (PLAYLIST_PROGID, "soundwave 재생목록")):
            base = rf"Software\Classes\{progid}"
            setval(base, "", label)
            setval(base + r"\DefaultIcon", "", icon)
            setval(base + r"\shell", "", "open")
            setval(base + r"\shell\open", "FriendlyAppName", "soundwave")
            setval(base + r"\shell\open\command", "", cmd)
        app = r"Software\Classes\Applications\soundwave.exe"
        setval(app, "FriendlyAppName", "soundwave")
        setval(app + r"\DefaultIcon", "", icon)
        setval(app + r"\shell\open\command", "", cmd)
        setval(CAP_KEY, "ApplicationName", "soundwave")
        setval(CAP_KEY, "ApplicationDescription", "foobar2000 스타일 음악 플레이어 (WASAPI 독점·끊김 없는 재생)")
        setval(CAP_KEY, "ApplicationIcon", icon)
        for ext in sorted(AUDIO_EXTS) + PLAYLIST_EXTS:
            pid = PLAYLIST_PROGID if ext in PLAYLIST_EXTS else PROGID
            setval(rf"Software\Classes\{ext}\OpenWithProgids", pid, "")
            setval(app + r"\SupportedTypes", ext, "")
            setval(CAP_KEY + r"\FileAssociations", ext, pid)
        setval(r"Software\RegisteredApplications", "soundwave", CAP_KEY)
    except OSError:
        return False
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x1000, None, None)  # SHCNE_ASSOCCHANGED
    except Exception:
        pass
    return True


def open_default_apps_settings():
    """설정 › 기본 앱 › soundwave 화면을 연다 (안 되면 기본 앱 첫 화면)."""
    if sys.platform != "win32":
        return False
    for uri in ("ms-settings:defaultapps?registeredAppUser=soundwave", "ms-settings:defaultapps"):
        try:
            os.startfile(uri)
            return True
        except OSError:
            continue
    return False
