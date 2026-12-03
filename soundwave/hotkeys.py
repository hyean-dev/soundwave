"""단축키: 동작 목록, 앱 내 단축키 기본값, 윈도우 전역 단축키(RegisterHotKey)."""
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence

# (id, 이름, 앱 내 기본, 전역 기본)
ACTIONS = [
    ("play_pause", "재생 / 일시정지", "Space", "Ctrl+Alt+Space"),
    ("stop", "정지", "Ctrl+Shift+Space", "Ctrl+Alt+End"),
    ("next", "다음 곡", "Ctrl+Right", "Ctrl+Alt+Right"),
    ("prev", "이전 곡", "Ctrl+Left", "Ctrl+Alt+Left"),
    ("seek_fwd", "앞으로 5초", "Shift+Right", "Ctrl+Alt+Shift+Right"),
    ("seek_back", "뒤로 5초", "Shift+Left", "Ctrl+Alt+Shift+Left"),
    ("vol_up", "볼륨 올리기", "Ctrl+Up", "Ctrl+Alt+Up"),
    ("vol_down", "볼륨 내리기", "Ctrl+Down", "Ctrl+Alt+Down"),
    ("mute", "음소거", "Ctrl+M", "Ctrl+Alt+M"),
    ("cycle_order", "재생 순서 바꾸기", "Ctrl+R", "Ctrl+Alt+R"),
    ("stop_after", "현재 곡 끝나면 정지", "Ctrl+Shift+E", ""),
    ("random_track", "무작위 곡 재생", "Ctrl+Shift+R", ""),
    ("enqueue", "재생 대기열에 추가", "Ctrl+Q", ""),
    ("toggle_window", "창 보이기 / 숨기기", "", "Ctrl+Alt+B"),
    ("goto_playing", "재생 중인 곡으로 이동", "Ctrl+J", ""),
    ("open_files", "파일 열기", "Ctrl+O", ""),
    ("add_folder", "폴더 추가", "Ctrl+Shift+O", ""),
    ("new_playlist", "새 재생목록", "Ctrl+N", ""),
    ("close_playlist", "재생목록 닫기", "Ctrl+W", ""),
    ("rename_playlist", "재생목록 이름 바꾸기", "F2", ""),
    ("next_playlist", "다음 재생목록", "Ctrl+PgDown", ""),
    ("prev_playlist", "이전 재생목록", "Ctrl+PgUp", ""),
    ("find", "재생목록에서 찾기", "Ctrl+F", ""),
    ("find_library", "라이브러리에서 찾기", "Ctrl+L", ""),
    ("properties", "태그 편집", "Alt+Return", ""),
    ("remove", "선택 항목 삭제", "Del", ""),
    ("crop", "선택 항목만 남기기", "Ctrl+Del", ""),
    ("toggle_library", "라이브러리 패널 보이기", "Ctrl+B", ""),
    ("toggle_lyrics", "가사 창 보이기", "Ctrl+Shift+L", ""),
    ("rescan", "라이브러리 다시 스캔", "F5", ""),
    ("always_on_top", "항상 위", "Ctrl+Shift+T", ""),
    ("preferences", "환경설정", "Ctrl+P", ""),
    ("shortcuts_help", "단축키 목록", "F1", ""),
]
ACTION_NAMES = {a[0]: a[1] for a in ACTIONS}

# 바꿀 수 없는 고정 키 (도움말 표시용)
FIXED_KEYS = [
    ("1 ~ 9", "곡의 10% ~ 90% 지점으로 이동"),
    ("0", "곡 처음으로"),
    ("Enter / 더블클릭", "선택한 곡 재생"),
    ("Esc", "검색창 비우기"),
    ("Alt + ↑ / ↓", "선택 항목 위/아래로 옮기기"),
    ("탭 빈 곳 더블클릭", "새 재생목록"),
    ("트레이 아이콘 클릭", "창 보이기/숨기기"),
    ("미디어 키 ⏯ ⏭ ⏮ ⏹", "재생 제어 (환경설정에서 끄기 가능)"),
]


def local_shortcut(settings, aid):
    d = settings.get("hotkeys_local", {})
    if aid in d:
        return d[aid]
    return next(a[2] for a in ACTIONS if a[0] == aid)


def global_shortcut(settings, aid):
    d = settings.get("hotkeys_global", {})
    if aid in d:
        return d[aid]
    return next(a[3] for a in ACTIONS if a[0] == aid)


# ---------------- Qt 키 → 윈도우 가상 키 코드 ----------------
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312

_K = Qt.Key
_VK = {
    _K.Key_Space: 0x20, _K.Key_PageUp: 0x21, _K.Key_PageDown: 0x22, _K.Key_End: 0x23,
    _K.Key_Home: 0x24, _K.Key_Left: 0x25, _K.Key_Up: 0x26, _K.Key_Right: 0x27,
    _K.Key_Down: 0x28, _K.Key_Insert: 0x2D, _K.Key_Delete: 0x2E, _K.Key_Return: 0x0D,
    _K.Key_Enter: 0x0D, _K.Key_Backspace: 0x08, _K.Key_Tab: 0x09, _K.Key_Escape: 0x1B,
    _K.Key_Pause: 0x13, _K.Key_Print: 0x2C, _K.Key_ScrollLock: 0x91,
    _K.Key_Comma: 0xBC, _K.Key_Period: 0xBE, _K.Key_Minus: 0xBD, _K.Key_Equal: 0xBB,
    _K.Key_Plus: 0xBB, _K.Key_Slash: 0xBF, _K.Key_Semicolon: 0xBA,
    _K.Key_BracketLeft: 0xDB, _K.Key_BracketRight: 0xDD, _K.Key_Backslash: 0xDC,
    _K.Key_Apostrophe: 0xDE, _K.Key_QuoteLeft: 0xC0,
    _K.Key_MediaTogglePlayPause: 0xB3, _K.Key_MediaPlay: 0xB3, _K.Key_MediaPause: 0xB3,
    _K.Key_MediaNext: 0xB0, _K.Key_MediaPrevious: 0xB1, _K.Key_MediaStop: 0xB2,
    _K.Key_VolumeUp: 0xAF, _K.Key_VolumeDown: 0xAE, _K.Key_VolumeMute: 0xAD,
}


def seq_to_win(seq_text):
    """'Ctrl+Alt+Right' → (modifiers, vk). 변환할 수 없으면 None."""
    if not seq_text:
        return None
    seq = QKeySequence(seq_text)
    if seq.isEmpty():
        return None
    combo = seq[0]
    key = combo.key()
    mods = combo.keyboardModifiers()
    m = 0
    if mods & Qt.KeyboardModifier.ControlModifier:
        m |= MOD_CONTROL
    if mods & Qt.KeyboardModifier.AltModifier:
        m |= MOD_ALT
    if mods & Qt.KeyboardModifier.ShiftModifier:
        m |= MOD_SHIFT
    if mods & Qt.KeyboardModifier.MetaModifier:
        m |= MOD_WIN
    k = int(key.value) if hasattr(key, "value") else int(key)
    keypad = bool(mods & Qt.KeyboardModifier.KeypadModifier)
    if int(_K.Key_A.value) <= k <= int(_K.Key_Z.value):
        vk = 0x41 + k - int(_K.Key_A.value)
    elif int(_K.Key_0.value) <= k <= int(_K.Key_9.value):
        vk = (0x60 if keypad else 0x30) + k - int(_K.Key_0.value)
    elif int(_K.Key_F1.value) <= k <= int(_K.Key_F24.value):
        vk = 0x70 + k - int(_K.Key_F1.value)
    else:
        vk = None
        for qk, code in _VK.items():
            if int(qk.value) == k:
                vk = code
                break
    if vk is None:
        return None
    return m, vk


MEDIA_KEYS = [  # (vk, 동작)
    (0xB3, "play_pause"), (0xB0, "next"), (0xB1, "prev"), (0xB2, "stop"),
]


class GlobalHotkeys:
    """윈도우 전역 단축키. 다른 OS에서는 아무것도 하지 않는다."""

    def __init__(self):
        self.hwnd = None
        self.ids = {}          # 등록 id → 동작
        self._next_id = 0xB000
        self.enabled = sys.platform == "win32"
        if self.enabled:
            import ctypes
            self._user32 = ctypes.windll.user32

    def register_all(self, hwnd, mapping: dict, media_keys: bool):
        """mapping: {동작: 단축키 문자열}. 실패한 항목 이름 목록을 돌려준다."""
        self.unregister_all()
        if not self.enabled:
            return []
        self.hwnd = int(hwnd)
        failed = []
        items = []
        for aid, text in mapping.items():
            w = seq_to_win(text)
            if text and w is None:
                failed.append(f"{ACTION_NAMES.get(aid, aid)} ({text}: 지원하지 않는 키)")
            elif w:
                items.append((aid, w[0], w[1], text))
        if media_keys:
            for vk, aid in MEDIA_KEYS:
                items.append((aid, 0, vk, "미디어 키"))
        for aid, mods, vk, text in items:
            hid = self._next_id
            self._next_id += 1
            ok = self._user32.RegisterHotKey(self.hwnd, hid, mods | MOD_NOREPEAT, vk)
            if ok:
                self.ids[hid] = aid
            else:
                failed.append(f"{ACTION_NAMES.get(aid, aid)} ({text}: 다른 프로그램이 사용 중)")
        return failed

    def unregister_all(self):
        if self.enabled and self.hwnd:
            for hid in list(self.ids):
                self._user32.UnregisterHotKey(self.hwnd, hid)
        self.ids.clear()

    def handle_native(self, event_type, message):
        """QWidget.nativeEvent에서 호출. 단축키면 동작 id를 돌려준다."""
        if not self.enabled or not self.ids:
            return None
        try:
            if bytes(event_type) != b"windows_generic_MSG":
                return None
            import ctypes.wintypes
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                return self.ids.get(int(msg.wParam))
        except Exception:
            return None
        return None
