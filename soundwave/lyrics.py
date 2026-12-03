"""가사 찾기·LRC 해석·가사 창.

찾는 순서: 곡 파일 태그 → 곡 옆 .lrc/.txt → 받아 둔 캐시 → LRCLIB(lrclib.net, 무료 공개 DB)
"""
import hashlib
import json
import re
import urllib.error
import urllib.parse
from pathlib import Path

import mutagen
from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from .config import data_dir

_TS = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.I)
_META = re.compile(r"^\[(ar|ti|al|by|re|ve|length|au|#):.*\]$", re.I)


def parse_lrc(text):
    """(시간초 목록 또는 None, 줄 목록). 시간 정보가 없으면 시간 목록은 None."""
    if not text:
        return None, []
    offset = 0.0
    m = _OFFSET.search(text)
    if m:
        offset = int(m.group(1)) / 1000.0
    timed, plain = [], []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if _META.match(line) or _OFFSET.fullmatch(line):
            continue
        stamps = list(_TS.finditer(line))
        if stamps and stamps[0].start() == 0:
            body = _TS.sub("", line).strip()
            body = re.sub(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>", "", body).strip()   # 단어 단위 시간 제거
            for st in stamps:
                frac = st.group(3) or "0"
                sec = int(st.group(1)) * 60 + int(st.group(2)) + int(frac) / (10 ** len(frac))
                timed.append((max(0.0, sec - offset), body))
        else:
            plain.append(line)
    if timed:
        timed.sort(key=lambda x: x[0])
        return [t for t, _ in timed], [b for _, b in timed]
    while plain and not plain[0]:
        plain.pop(0)
    while plain and not plain[-1]:
        plain.pop()
    return None, plain


def _text(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "\n".join(_text(x) for x in v if x is not None)
    if hasattr(v, "text") and not isinstance(v, str):
        t = v.text
        return t if isinstance(t, str) else _text(list(t))
    if hasattr(v, "value") and not isinstance(v, (str, bytes)):
        return _text(v.value)
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return str(v)


def embedded_lyrics(path):
    try:
        m = mutagen.File(path)
    except Exception:
        return ""
    tags = getattr(m, "tags", None) if m is not None else None
    if tags is None:
        return ""
    try:
        if hasattr(tags, "getall"):                       # ID3
            for fid in ("SYLT", "USLT"):
                frames = tags.getall(fid)
                if fid == "SYLT" and frames:
                    f = frames[0]
                    # SYLT: [(글, 밀리초)] → LRC로
                    lines = []
                    for txt, ms in getattr(f, "text", []):
                        if isinstance(ms, int):
                            lines.append(f"[{ms // 60000:02d}:{ms / 1000 % 60:05.2f}]{txt}")
                    if lines:
                        return "\n".join(lines)
                if fid == "USLT" and frames:
                    return _text(frames[0])
        keys = {str(k).lower(): k for k in tags.keys()}
        for cand in ("syncedlyrics", "lyrics", "unsyncedlyrics", "unsynced lyrics", "©lyr",
                     "wm/lyrics", "lyrics-eng"):
            k = keys.get(cand)
            if k is not None:
                t = _text(tags[k]).strip()
                if t:
                    return t
    except Exception:
        return ""
    return ""


def sidecar_lyrics(path):
    p = Path(path)
    for ext in (".lrc", ".LRC", ".txt"):
        f = p.with_suffix(ext)
        if f.exists():
            raw = f.read_bytes()
            for enc in ("utf-8-sig", "cp949", "utf-16"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
    return ""


def _cache_path(track):
    key = f"{track.display_artist}|{track.title}|{track.album}|{int(track.duration)}".lower()
    d = data_dir() / "lyrics"
    d.mkdir(exist_ok=True)
    return d / (hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")


def _http_json(url):
    from .updater import _get
    req_url = url
    try:
        with _get(req_url, timeout=12) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def fetch_lrclib(track):
    artist = track.display_artist
    if not track.title or not artist:
        return None
    q = {"track_name": track.title, "artist_name": artist}
    if track.album:
        q["album_name"] = track.album
    if track.duration:
        q["duration"] = str(int(round(track.duration)))
    base = "https://lrclib.net/api"
    data = _http_json(f"{base}/get?{urllib.parse.urlencode(q)}")
    if not data or not (data.get("syncedLyrics") or data.get("plainLyrics")):
        res = _http_json(f"{base}/search?{urllib.parse.urlencode({'track_name': track.title, 'artist_name': artist})}") or []
        best = None
        for r in res:
            if not (r.get("syncedLyrics") or r.get("plainLyrics")):
                continue
            diff = abs((r.get("duration") or 0) - (track.duration or 0))
            if track.duration and diff > 4:
                continue
            score = (bool(r.get("syncedLyrics")), -diff)
            if best is None or score > best[0]:
                best = (score, r)
        data = best[1] if best else data
    if not data:
        return None
    if data.get("instrumental"):
        return {"text": "", "instrumental": True}
    return {"text": data.get("syncedLyrics") or data.get("plainLyrics") or "", "instrumental": False}


class LyricsLoader(QThread):
    loaded = Signal(object, str, str)     # track, 가사 원문, 출처

    def __init__(self, track, online=True, force_online=False, parent=None):
        super().__init__(parent)
        self.track = track
        self.online = online
        self.force_online = force_online

    def run(self):
        t = self.track
        if not self.force_online:
            txt = embedded_lyrics(t.path)
            if txt.strip():
                self.loaded.emit(t, txt, "파일 태그")
                return
            txt = sidecar_lyrics(t.path)
            if txt.strip():
                self.loaded.emit(t, txt, Path(t.path).with_suffix(".lrc").name)
                return
        cache = _cache_path(t)
        if not self.force_online and cache.exists():
            try:
                c = json.loads(cache.read_text(encoding="utf-8"))
                if c.get("text") or c.get("instrumental"):
                    self.loaded.emit(t, c.get("text", ""), "연주곡 (LRCLIB)" if c.get("instrumental") else "LRCLIB (저장됨)")
                    return
            except (OSError, ValueError):
                pass
        if not self.online:
            self.loaded.emit(t, "", "")
            return
        try:
            res = fetch_lrclib(t)
        except Exception as e:
            self.loaded.emit(t, "", f"error:{e}")
            return
        if res is None:
            self.loaded.emit(t, "", "")
            return
        try:
            cache.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        self.loaded.emit(t, res["text"], "연주곡 (LRCLIB)" if res["instrumental"] else "LRCLIB")


class LyricsPanel(QWidget):
    seekRequested = Signal(float)

    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self.track = None
        self.times = None
        self.current = -1
        self._loader = None
        self._user_scroll_until = 0
        self._font_size = int(self.s.get("lyrics_font_size", 12))
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 6)
        top = QHBoxLayout()
        self.source = QLabel("")
        self.source.setStyleSheet("color: gray;")
        top.addWidget(self.source, 1)
        for text, tip, fn in (("A−", "글자 작게", lambda: self._zoom(-1)),
                              ("A+", "글자 크게", lambda: self._zoom(1)),
                              ("↻", "온라인에서 다시 찾기", self.refetch)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFixedWidth(34)
            b.clicked.connect(fn)
            top.addWidget(b)
        v.addLayout(top)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(False)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setStyleSheet("QListWidget { border: none; background: transparent; }"
                                "QListWidget::item { padding: 5px 4px; }")
        self.list.itemClicked.connect(self._clicked)
        self.list.verticalScrollBar().sliderPressed.connect(self._user_scrolled)
        self.list.viewport().installEventFilter(self)
        v.addWidget(self.list, 1)
        self._set_message("재생 중인 곡이 없어")

    # 화면
    def eventFilter(self, obj, e):
        if e.type() == e.Type.Wheel:
            self._user_scrolled()
        return False

    def _user_scrolled(self):
        import time
        self._user_scroll_until = time.monotonic() + 4

    def _zoom(self, d):
        self._font_size = max(8, min(30, self._font_size + d))
        self.s["lyrics_font_size"] = self._font_size
        self.s.save()
        self._apply_fonts()

    def _apply_fonts(self):
        for i in range(self.list.count()):
            it = self.list.item(i)
            f = QFont(self.list.font())
            f.setPointSize(self._font_size + (2 if i == self.current else 0))
            f.setBold(i == self.current)
            it.setFont(f)

    def _set_message(self, msg):
        self.times = None
        self.current = -1
        self.list.clear()
        it = QListWidgetItem(msg)
        it.setTextAlignment(Qt.AlignCenter)
        it.setForeground(self.palette().placeholderText())
        self.list.addItem(it)

    # 불러오기
    def set_track(self, track):
        if track is self.track:
            return
        self.track = track
        if track is None:
            self.source.setText("")
            self._set_message("재생 중인 곡이 없어")
            return
        self._load(force_online=False)

    def refetch(self):
        if self.track is not None:
            self._load(force_online=True)

    def _load(self, force_online):
        self.source.setText("가사 찾는 중…")
        self._set_message("가사 찾는 중…")
        ld = LyricsLoader(self.track, online=self.s.get("lyrics_online", True), force_online=force_online, parent=self)
        ld.loaded.connect(self._loaded)
        self._loader = ld
        ld.start()

    def _loaded(self, track, text, source):
        if track is not self.track:
            return
        if source.startswith("error:"):
            self.source.setText("온라인 검색 실패")
            self._set_message("가사를 가져오지 못했어 (인터넷 연결 확인)")
            return
        if source.startswith("연주곡"):
            self.source.setText(source)
            self._set_message("♪ 연주곡")
            return
        times, lines = parse_lrc(text)
        if not lines:
            self.source.setText("")
            msg = "가사를 찾지 못했어"
            if not self.s.get("lyrics_online", True):
                msg += "\n(환경설정에서 온라인 가사 찾기가 꺼져 있음)"
            msg += "\n곡과 같은 이름의 .lrc 파일을 옆에 두면 그걸 보여줘"
            self._set_message(msg)
            return
        self.source.setText(f"출처: {source}" + ("" if times else " · 시간 정보 없음"))
        self.times = times
        self.current = -1
        self.list.clear()
        for ln in lines:
            it = QListWidgetItem(ln if ln else " ")
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
            self.list.addItem(it)
        self._apply_fonts()
        if times:
            self._dim_all()
        self.list.scrollToTop()

    def _dim_all(self):
        dim = self.palette().placeholderText()
        for i in range(self.list.count()):
            self.list.item(i).setForeground(dim)

    # 재생 위치 따라가기
    def update_position(self, pos):
        if not self.times:
            return
        import bisect
        i = bisect.bisect_right(self.times, pos + 0.15) - 1
        if i == self.current:
            return
        old = self.current
        self.current = i
        normal = self.palette().placeholderText()
        hi = self.palette().highlight()
        for j in (old, i):
            if 0 <= j < self.list.count():
                it = self.list.item(j)
                f = QFont(self.list.font())
                f.setPointSize(self._font_size + (2 if j == i else 0))
                f.setBold(j == i)
                it.setFont(f)
                it.setForeground(hi if j == i else normal)
        import time
        if 0 <= i < self.list.count() and time.monotonic() > self._user_scroll_until:
            self.list.scrollToItem(self.list.item(i), QAbstractItemView.PositionAtCenter)

    def _clicked(self, item):
        if not self.times:
            return
        row = self.list.row(item)
        if 0 <= row < len(self.times):
            self.seekRequested.emit(self.times[row])
            self._user_scroll_until = 0
