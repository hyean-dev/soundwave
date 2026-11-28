"""재생목록 데이터·표 모델·표 화면."""
import json
import random

from PySide6.QtCore import (QAbstractTableModel, QMimeData, QModelIndex, QSortFilterProxyModel,
                            Qt, Signal)
from PySide6.QtGui import QDragLeaveEvent, QFont
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from .tags import Track, fmt_time, parse_int

ROWS_MIME = "application/x-soundwave-rows"

COLUMNS = [
    ("playing", ""),
    ("tracknumber", "#"),
    ("artist", "아티스트"),
    ("title", "제목"),
    ("album", "앨범"),
    ("date", "연도"),
    ("duration", "길이"),
    ("format", "형식"),
    ("bitrate", "비트레이트"),
    ("genre", "장르"),
]
COL_INDEX = {c[0]: i for i, c in enumerate(COLUMNS)}


def index_of(seq, obj):
    for i, x in enumerate(seq):
        if x is obj:
            return i
    return -1


class Playlist:
    def __init__(self, name, tracks=None):
        self.name = name
        self.tracks: list[Track] = tracks or []
        self.shuffle: list[Track] = []
        self.model = None
        self.proxy = None
        self.view = None

    def next_shuffled(self, cur):
        tr = self.tracks
        if not tr:
            return None
        ids = {id(t) for t in tr}
        if len(self.shuffle) != len(tr) or any(id(t) not in ids for t in self.shuffle):
            order = tr[:]
            random.shuffle(order)
            if cur is not None and index_of(order, cur) >= 0:
                order.remove(cur)
                order.insert(0, cur)
            self.shuffle = order
        i = index_of(self.shuffle, cur)
        if i < 0:
            return self.shuffle[0]
        if i + 1 < len(self.shuffle):
            return self.shuffle[i + 1]
        order = tr[:]
        random.shuffle(order)
        if len(order) > 1 and order[0] is cur:
            order.append(order.pop(0))
        self.shuffle = order
        return order[0]


class PlaylistModel(QAbstractTableModel):
    changed = Signal()                       # 내용이 바뀜 (저장용)
    filesDropped = Signal(object, int)       # 탐색기에서 끌어온 경로, 넣을 위치

    def __init__(self, playlist: Playlist, player_state):
        super().__init__()
        self.pl = playlist
        self.state = player_state            # MainWindow: playing_track / engine.state / queue
        self._bold = QFont()
        self._bold.setBold(True)

    # 기본
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.pl.tracks)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section][1]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        t = self.pl.tracks[index.row()]
        key = COLUMNS[index.column()][0]
        playing = self.state.playing_track is t
        if role == Qt.DisplayRole:
            if key == "playing":
                q = self.state.queue_position(t)
                if playing:
                    mark = "❚❚" if self.state.engine.state == "paused" else "▶"
                    return f"{mark}" + (f" [{q}]" if q else "")
                return f"[{q}]" if q else ""
            if key == "duration":
                return fmt_time(t.duration)
            if key == "bitrate":
                return f"{t.bitrate} kbps" if t.bitrate else ""
            if key == "tracknumber":
                n = parse_int(t.tracknumber)
                return str(n) if n else ""
            if key == "artist":
                return t.display_artist
            return getattr(t, key, "")
        if role == Qt.TextAlignmentRole:
            if key in ("duration", "bitrate", "tracknumber"):
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if key == "playing":
                return int(Qt.AlignCenter)
        if role == Qt.FontRole and playing:
            return self._bold
        if role == Qt.ToolTipRole:
            return t.path
        if role == Qt.UserRole:
            return t
        return None

    def flags(self, index):
        # 곡 칸 자체에는 놓을 수 없게 해서 "칸 네모" 대신 줄 사이 선으로 놓을 위치를 보여 준다
        if not index.isValid():
            return Qt.ItemIsDropEnabled
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled

    # 끌어 놓기
    def supportedDropActions(self):
        return Qt.MoveAction | Qt.CopyAction

    def mimeTypes(self):
        return [ROWS_MIME, "text/uri-list"]

    def mimeData(self, indexes):
        rows = sorted({i.row() for i in indexes})
        md = QMimeData()
        md.setData(ROWS_MIME, json.dumps({"pl": id(self.pl), "rows": rows}).encode())
        md.setUrls([])
        return md

    # 편집
    def refresh(self):
        self.beginResetModel()
        self.endResetModel()

    def refresh_rows(self, tracks):
        for t in tracks:
            r = index_of(self.pl.tracks, t)
            if r >= 0:
                self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLUMNS) - 1))

    def insert_tracks(self, tracks, row=-1):
        if not tracks:
            return
        if row < 0 or row > len(self.pl.tracks):
            row = len(self.pl.tracks)
        self.beginInsertRows(QModelIndex(), row, row + len(tracks) - 1)
        self.pl.tracks[row:row] = tracks
        self.endInsertRows()
        self.changed.emit()

    def replace_tracks(self, tracks):
        self.beginResetModel()
        self.pl.tracks = list(tracks)
        self.endResetModel()
        self.changed.emit()

    def remove_rows(self, rows):
        for r in sorted(set(rows), reverse=True):
            if 0 <= r < len(self.pl.tracks):
                self.beginRemoveRows(QModelIndex(), r, r)
                del self.pl.tracks[r]
                self.endRemoveRows()
        self.changed.emit()

    def move_rows(self, rows, target):
        rows = sorted(set(r for r in rows if 0 <= r < len(self.pl.tracks)))
        if not rows:
            return []
        moving = [self.pl.tracks[r] for r in rows]
        rs = set(rows)
        rest = [t for i, t in enumerate(self.pl.tracks) if i not in rs]
        target -= sum(1 for r in rows if r < target)
        target = max(0, min(target, len(rest)))
        self.beginResetModel()
        self.pl.tracks = rest[:target] + moving + rest[target:]
        self.endResetModel()
        self.changed.emit()
        return list(range(target, target + len(moving)))

    def sort(self, column, order=Qt.AscendingOrder):
        key = COLUMNS[column][0]
        if key == "playing":
            return

        def k(t):
            if key == "tracknumber":
                return (t.album_artist.lower(), t.album.lower(), parse_int(t.discnumber), parse_int(t.tracknumber))
            if key in ("duration", "bitrate"):
                return getattr(t, key) or 0
            if key == "artist":
                return t.display_artist.lower()
            return str(getattr(t, key, "")).lower()

        self.layoutAboutToBeChanged.emit()
        self.pl.tracks.sort(key=k, reverse=(order == Qt.DescendingOrder))
        self.layoutChanged.emit()
        self.changed.emit()


class PlaylistFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self._words = []
        self.setDynamicSortFilter(False)

    def set_text(self, text):
        self._words = [w for w in text.lower().split() if w]
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self._words:
            return True
        t = self.sourceModel().pl.tracks[row]
        hay = f"{t.title} {t.artist} {t.albumartist} {t.album} {t.genre} {t.date}".lower()
        return all(w in hay for w in self._words)

    def sort(self, column, order=Qt.AscendingOrder):
        self.sourceModel().sort(column, order)

    @property
    def active(self):
        return bool(self._words)


class PlaylistView(QTableView):
    activatedTrack = Signal(object)

    def __init__(self, playlist: Playlist):
        super().__init__()
        self.pl = playlist
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setSortingEnabled(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(22)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        h = self.horizontalHeader()
        h.setSectionsMovable(True)
        h.setSectionsClickable(True)
        h.setSortIndicatorShown(False)
        h.setHighlightSections(False)
        h.setStretchLastSection(False)
        h.setSectionResizeMode(QHeaderView.Interactive)
        self.doubleClicked.connect(self._activate)
        self.setStyleSheet(
            "QTableView { outline: 0; }"
            "QTableView::item { border: none; padding: 0 4px; }"
            "QTableView::item:selected { background: palette(highlight); color: palette(highlighted-text); }"
        )

    def default_widths(self):
        widths = {"playing": 46, "tracknumber": 34, "artist": 170, "title": 260, "album": 200,
                  "date": 50, "duration": 56, "format": 60, "bitrate": 80, "genre": 100}
        for i, (k, _) in enumerate(COLUMNS):
            self.setColumnWidth(i, widths.get(k, 100))

    def _activate(self, index):
        t = index.data(Qt.UserRole)
        if t is not None:
            self.activatedTrack.emit(t)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() == Qt.NoModifier:
            idx = self.currentIndex()
            if idx.isValid():
                self._activate(idx)
            return
        if e.modifiers() == Qt.AltModifier and e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.move_selection(-1 if e.key() == Qt.Key_Up else 1)
            return
        super().keyPressEvent(e)

    # 선택
    def selected_source_rows(self):
        proxy = self.model()
        rows = {proxy.mapToSource(i).row() for i in self.selectionModel().selectedRows()}
        return sorted(rows)

    def selected_tracks(self):
        return [self.pl.tracks[r] for r in self.selected_source_rows()]

    def select_source_rows(self, rows, scroll=True):
        proxy = self.model()
        sm = self.selectionModel()
        sm.clearSelection()
        first = None
        for r in rows:
            pi = proxy.mapFromSource(proxy.sourceModel().index(r, 0))
            if pi.isValid():
                sm.select(pi, sm.SelectionFlag.Select | sm.SelectionFlag.Rows)
                if first is None:
                    first = pi
        if first is not None:
            sm.setCurrentIndex(first, sm.SelectionFlag.NoUpdate)
            if scroll:
                self.scrollTo(first, QAbstractItemView.PositionAtCenter)

    def move_selection(self, delta):
        proxy = self.model()
        if proxy.active:
            return
        rows = self.selected_source_rows()
        if not rows:
            return
        n = len(self.pl.tracks)
        if delta < 0 and rows[0] == 0 or delta > 0 and rows[-1] == n - 1:
            return
        target = rows[0] - 1 if delta < 0 else rows[-1] + 2
        new_rows = proxy.sourceModel().move_rows(rows, target)
        self.select_source_rows(new_rows, scroll=False)
        if new_rows:
            self.scrollTo(proxy.mapFromSource(proxy.sourceModel().index(new_rows[0], 0)))

    # 끌어 놓기
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(ROWS_MIME) or md.hasUrls():
            e.acceptProposedAction()
            super().dragEnterEvent(e)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        md = e.mimeData()
        if md.hasFormat(ROWS_MIME) or md.hasUrls():
            super().dragMoveEvent(e)
            e.setDropAction(Qt.CopyAction if md.hasUrls() else Qt.MoveAction)
            e.accept()
        else:
            e.ignore()

    def _drop_row(self, pos):
        proxy = self.model()
        idx = self.indexAt(pos)
        if not idx.isValid():
            return len(self.pl.tracks)
        r = proxy.mapToSource(idx).row()
        if pos.y() > self.visualRect(idx).center().y():
            r += 1
        return r

    def _clear_drop_indicator(self):
        # 기본 dropEvent를 건너뛰므로 놓기 표시·자동 스크롤을 직접 정리 (안 하면 흔적이 남음)
        QTableView.dragLeaveEvent(self, QDragLeaveEvent())
        self.setState(QAbstractItemView.NoState)
        self.viewport().update()

    def dragLeaveEvent(self, e):
        super().dragLeaveEvent(e)
        self.viewport().update()

    def dropEvent(self, e):
        try:
            self._drop(e)
        finally:
            self._clear_drop_indicator()

    def _drop(self, e):
        md = e.mimeData()
        proxy = self.model()
        model = proxy.sourceModel()
        pos = e.position().toPoint()
        if md.hasFormat(ROWS_MIME):
            info = json.loads(bytes(md.data(ROWS_MIME)).decode())
            if info.get("pl") == id(self.pl) and not proxy.active:
                new_rows = model.move_rows(info["rows"], self._drop_row(pos))
                self.select_source_rows(new_rows, scroll=False)
            e.setDropAction(Qt.CopyAction)   # 원본 삭제를 막는다
            e.accept()
            return
        if md.hasUrls():
            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            row = -1 if proxy.active else self._drop_row(pos)
            model.filesDropped.emit(paths, row)
            e.setDropAction(Qt.CopyAction)
            e.accept()
            return
        e.ignore()
