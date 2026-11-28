"""진입점: 중복 실행 방지(이미 켜져 있으면 파일만 넘김) 후 메인 창 실행."""
import getpass
import json
import os
import sys

from PySide6.QtCore import QByteArray
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from .config import APP_NAME, Settings


def _server_name():
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return f"{APP_NAME}-{user}"


def _fix_alternate_rows(app):
    """윈도우 다크 모드 팔레트는 '번갈아 줄' 색을 강조색(진한 파랑)으로 줘서 줄무늬가 요란함 →
    바탕색보다 아주 조금만 밝거나 어둡게 맞춘다."""
    from PySide6.QtGui import QPalette
    pal = app.palette()
    base = pal.color(QPalette.Base)
    alt = base.lighter(130) if base.lightness() < 128 else base.darker(104)
    for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
        pal.setColor(group, QPalette.AlternateBase, alt)
    app.setPalette(pal)


def selftest(out_path):
    """빌드 검증용: 묶인 라이브러리가 모두 불러와지고 실제로 디코딩되는지 확인."""
    import math
    import struct
    import tempfile
    import traceback
    import wave
    from pathlib import Path
    lines = []
    try:
        import av
        import mutagen
        import numpy
        import sounddevice as sd
        import PySide6.QtWidgets  # noqa: F401
        from . import audio, mainwindow, updater, winassoc  # noqa: F401
        from .config import APP_VERSION
        lines.append(f"version {APP_VERSION}")
        lines.append(f"av {av.__version__} / numpy {numpy.__version__} / mutagen {mutagen.version_string}")
        lines.append(f"portaudio {sd.get_portaudio_version()[1]}")
        for c in ("flac", "mp3", "aac", "alac", "opus", "vorbis", "ape", "wavpack", "dsd_lsbf"):
            av.Codec(c, "r")
        lines.append("codecs ok")
        wav = Path(tempfile.gettempdir()) / "soundwave-selftest.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(44100)
            w.writeframes(b"".join(struct.pack("<hh", int(8000 * math.sin(i / 20)), 0) for i in range(44100)))
        d = audio.Decoder(str(wav))
        n = 0
        while (x := d.read()) is not None:
            n += len(x)
        d.close()
        if n != 44100:
            raise RuntimeError(f"decode frames {n}")
        lines.append("decode ok")
        if winassoc.available():
            if not winassoc.register():
                raise RuntimeError("file association register failed")
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\RegisteredApplications") as k:
                winreg.QueryValueEx(k, "soundwave")
            lines.append("file association ok")
        lines.append("OK")
    except Exception:
        lines.append("FAIL")
        lines.append(traceback.format_exc())
    Path(out_path).write_text("\n".join(lines), encoding="utf-8")
    return 0 if lines[-1] == "OK" else 1


def main():
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if i + 1 < len(sys.argv) else "selftest.txt"
        return selftest(out)
    if sys.platform == "win32":
        try:  # 작업 표시줄 아이콘을 python 대신 soundwave로
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("soundwave.player")
        except Exception:
            pass
    args = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")]
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    # 윈도우 11 기본 테마는 표의 칸마다 둥근 선택 상자를 따로 그려 줄이 끊겨 보임 →
    # Fusion(다크 모드 따라감)으로 통일해 선택 줄을 한 덩어리로
    app.setStyle("Fusion")
    _fix_alternate_rows(app)
    try:
        app.styleHints().colorSchemeChanged.connect(lambda *_: _fix_alternate_rows(app))
    except AttributeError:
        pass

    name = _server_name()
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(QByteArray(json.dumps(args or ["--show"]).encode("utf-8")))
        sock.flush()
        sock.waitForBytesWritten(1000)
        sock.disconnectFromServer()
        return 0

    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)

    settings = Settings()
    from . import updater
    if settings.get("auto_update", True):
        pend = updater.pending_update()      # 지난번에 받아 두고 적용 못 한 업데이트
        if pend and updater.launch_installer(pend, restart=True, args=args):
            server.close()
            return 0
    updater.cleanup_old()

    from .mainwindow import MainWindow, app_icon
    app.setWindowIcon(app_icon())
    win = MainWindow(settings)
    win.show()

    def on_conn():
        c = server.nextPendingConnection()
        if c is None:
            return

        def read():
            try:
                paths = json.loads(bytes(c.readAll()).decode("utf-8"))
            except ValueError:
                return
            files = [p for p in paths if p != "--show"]
            win.show_window()
            if files:
                win.open_from_shell(files)

        c.readyRead.connect(read)
        if c.bytesAvailable():
            read()

    server.newConnection.connect(on_conn)
    if args:
        win.open_from_shell(args)
    from . import winassoc
    winassoc.register()          # 기본 앱 목록·'연결 프로그램'에 나오게 (내 계정에만, 매번 경로 갱신)
    rc = app.exec()
    server.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
