"""왼쪽 라이브러리 패널(트리) + 재생 중 정보(앨범아트)."""
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from .tags import parse_int

UNKNOWN = "(알 수 없음)"


def _album_label(t):
    a = t.album or UNKNOWN
    y = (t.date or "")[:4]
    return f"{a} ({y})" if y else a


def _track_label(t):
    n = parse_int(t.tracknumber)
    d = parse_int(t.discnumber)
    num = (f"{d}-{n:02d}" if d > 1 else f"{n:02d}") if n else ""
    return f"{num}. {t.title}" if num else t.title


def _track_sort(t):
    return (parse_int(t.discnumber), parse_int(t.tracknumber), t.title.lower())


VIEWS = [
    ("아티스트 › 앨범", [lambda t: t.album_artist or UNKNOWN, _album_label]),
    ("앨범", [lambda t: f"{t.album or UNKNOWN} — {t.album_artist or UNKNOWN}"]),
    ("장르 › 아티스트 › 앨범", [lambda t: t.genre or UNKNOWN, lambda t: t.album_artist or UNKNOWN, _album_label]),
    ("연도 › 앨범", [lambda t: (t.date or "")[:4] or UNKNOWN, lambda t: f"{t.album or UNKNOWN} — {t.album_artist or UNKNOWN}"]),
    ("폴더", [lambda t: str(Path(t.path).parent)]),
]


class LibraryTree(QTreeWidget):
    def mimeData(self, items):
        md = QMimeData()
        tracks = collect_tracks(items)
        md.setUrls([QUrl.fromLocalFile(t.path) for t in tracks])
        return md


def collect_tracks(items):
    out, seen = [], set()

    def walk(it):
        t = it.data(0, Qt.UserRole)
        if t is not None:
            if id(t) not in seen:
                seen.add(id(t))
                out.append(t)
            return
        for i in range(it.childCount()):
            walk(it.child(i))

    for it in items:
        walk(it)
    return out


class LibraryPanel(QWidget):
    sendTracks = Signal(object, str)     # tracks, mode: play / add / new
    editTags = Signal(object)
    rescanRequested = Signal()
    configureRequested = Signal()

    def __init__(self, view_index=0):
        super().__init__()
        self.tracks = []
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.view_combo = QComboBox()
        self.view_combo.addItems([n for n, _ in VIEWS])
        self.view_combo.setCurrentIndex(view_index if 0 <= view_index < len(VIEWS) else 0)
        self.view_combo.currentIndexChanged.connect(self.rebuild)
        top.addWidget(self.view_combo, 1)
        self.rescan_btn = QPushButton("스캔")
        self.rescan_btn.setToolTip("라이브러리 다시 스캔 (F5)")
        self.rescan_btn.clicked.connect(self.rescanRequested)
        top.addWidget(self.rescan_btn)
        v.addLayout(top)
        self.search = QLineEdit()
        self.search.setPlaceholderText("라이브러리 검색 (Ctrl+L)")
        self.search.setClearButtonEnabled(True)
        v.addWidget(self.search)
        self._timer = QTimer(self, singleShot=True, interval=250)
        self._timer.timeout.connect(self.rebuild)
        self.search.textChanged.connect(lambda _: self._timer.start())
        self.tree = LibraryTree()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragOnly)
        self.tree.setUniformRowHeights(True)
        self.tree.itemDoubleClicked.connect(self._double)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.tree, 1)
        self.status = QLabel("")
        self.status.setStyleSheet("color: gray;")
        v.addWidget(self.status)
        self.empty_hint = QPushButton("음악 폴더 지정하기…")
        self.empty_hint.clicked.connect(self.configureRequested)
        v.addWidget(self.empty_hint)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.search.text():
            self.search.clear()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.tree.hasFocus():
            tr = self.selected_tracks()
            if tr:
                self.sendTracks.emit(tr, "play")
            return
        super().keyPressEvent(e)

    def set_tracks(self, tracks, has_folders=True):
        self.tracks = tracks
        self.empty_hint.setVisible(not has_folders)
        self.rebuild()

    def selected_tracks(self):
        return collect_tracks(self.tree.selectedItems())

    def rebuild(self):
        words = [w for w in self.search.text().lower().split() if w]
        tracks = self.tracks
        if words:
            def ok(t):
                hay = f"{t.title} {t.artist} {t.albumartist} {t.album} {t.genre} {t.date}".lower()
                return all(w in hay for w in words)
            tracks = [t for t in tracks if ok(t)]
        levels = VIEWS[self.view_combo.currentIndex()][1]
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        root = QTreeWidgetItem([f"모든 음악 ({len(tracks)})"])
        self.tree.addTopLevelItem(root)
        groups = {}
        for t in tracks:
            node = groups
            for fn in levels:
                node = node.setdefault(fn(t), {})
            node.setdefault(None, []).append(t)

        def build(parent, node):
            keys = sorted((k for k in node if k is not None), key=lambda s: (s == UNKNOWN, s.lower()))
            total = 0
            for k in keys:
                it = QTreeWidgetItem([k])
                parent.addChild(it)
                n = build(it, node[k])
                it.setText(0, f"{k}  ({n})")
                total += n
            leaves = sorted(node.get(None, []), key=_track_sort)
            for t in leaves:
                it = QTreeWidgetItem([_track_label(t)])
                it.setData(0, Qt.UserRole, t)
                it.setToolTip(0, t.path)
                parent.addChild(it)
            return total + len(leaves)

        build(root, groups)
        root.setExpanded(True)
        if words and root.childCount() <= 30:
            self.tree.expandToDepth(1)
        self.tree.setUpdatesEnabled(True)

    def _double(self, item, col):
        tr = collect_tracks([item])
        if tr:
            self.sendTracks.emit(tr, "play")

    def _menu(self, pos):
        tr = self.selected_tracks()
        if not tr:
            return
        m = QMenu(self)
        m.addAction(f"재생 ({len(tr)}곡)", lambda: self.sendTracks.emit(tr, "play"))
        m.addAction("현재 재생목록에 추가", lambda: self.sendTracks.emit(tr, "add"))
        m.addAction("새 재생목록으로 보내기", lambda: self.sendTracks.emit(tr, "new"))
        m.addSeparator()
        m.addAction("태그 편집…", lambda: self.editTags.emit(tr))
        m.exec(self.tree.viewport().mapToGlobal(pos))


class ArtLabel(QWidget):
    """앨범 커버: 그릴 때마다 지금 칸 크기에 맞춰 줄이므로 창을 줄여도 넘치지 않는다."""

    def __init__(self):
        super().__init__()
        self.pix = None
        self.setMinimumSize(60, 60)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

    def set_pixmap(self, pm):
        self.pix = pm
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self.rect()
        p.fillRect(r, self.palette().base())
        p.setPen(self.palette().mid().color())
        p.drawRect(r.adjusted(0, 0, -1, -1))
        inner = r.adjusted(4, 4, -4, -4)
        if self.pix is None or self.pix.isNull():
            f = self.font()
            f.setPointSize(max(12, min(40, inner.height() // 3)))
            p.setFont(f)
            p.setPen(self.palette().text().color())
            p.drawText(inner, Qt.AlignCenter, "♪")
            return
        sz = self.pix.size().scaled(inner.size(), Qt.KeepAspectRatio)
        x = inner.x() + (inner.width() - sz.width()) // 2
        y = inner.y() + (inner.height() - sz.height()) // 2
        p.drawPixmap(x, y, sz.width(), sz.height(), self.pix)


class NowPlayingPanel(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 6, 0, 0)
        self.art = ArtLabel()
        v.addWidget(self.art, 1)
        self.title = QLabel("")
        f = self.title.font()
        f.setBold(True)
        f.setPointSize(f.pointSize() + 1)
        self.title.setFont(f)
        self.title.setWordWrap(True)
        self.sub = QLabel("")
        self.sub.setWordWrap(True)
        self.sub.setStyleSheet("color: gray;")
        v.addWidget(self.title)
        v.addWidget(self.sub)
        self.set_track(None, None)

    def set_track(self, t, cover: bytes | None):
        if t is None:
            self.title.setText("재생 중인 곡 없음")
            self.sub.setText("")
        else:
            self.title.setText(t.title)
            parts = [t.display_artist, t.album, (t.date or "")[:4]]
            self.sub.setText(" · ".join(p for p in parts if p))
        pm = None
        if cover:
            pm = QPixmap()
            if not pm.loadFromData(cover):
                pm = None
            elif max(pm.width(), pm.height()) > 1200:      # 큰 원본은 미리 줄여 둠
                pm = pm.scaled(1200, 1200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.art.set_pixmap(pm)
