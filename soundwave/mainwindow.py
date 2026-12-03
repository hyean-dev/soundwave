"""메인 창."""
import json
import math
import os
import queue
import random
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget, QFileDialog, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QSlider,
                               QSplitter, QStyle, QSystemTrayIcon, QTabWidget, QToolBar,
                               QVBoxLayout, QWidget)

from .audio import AudioEngine
from .config import APP_NAME, APP_VERSION, AUDIO_EXTS, ORDERS, data_dir, resource_path
from .dialogs import SettingsDialog, ShortcutsDialog, TagEditorDialog
from .hotkeys import ACTIONS, GlobalHotkeys, global_shortcut, local_shortcut
from .library import LibraryDB, LibraryScanner, TrackLoader
from .library_panel import LibraryPanel, NowPlayingPanel
from .lyrics import LyricsPanel
from .playlist import (COL_INDEX, COLUMNS, Playlist, PlaylistFilter, PlaylistModel, PlaylistView,
                       index_of)
from .tags import Track, TagError, fmt_time, get_cover, read_track, write_tags
from . import updater, winassoc

ORDER_KEYS = [k for k, _ in ORDERS]


def app_icon():
    p = resource_path("assets/soundwave.png")
    return QIcon(str(p)) if p.exists() else QApplication.style().standardIcon(QStyle.SP_MediaPlay)


class ClickSlider(QSlider):
    """클릭한 위치로 바로 이동하는 슬라이더."""
    jumped = Signal(int)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            opt_w = self.width() if self.orientation() == Qt.Horizontal else self.height()
            pos = e.position().x() if self.orientation() == Qt.Horizontal else e.position().y()
            val = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(pos), opt_w)
            self.setValue(val)
            self.jumped.emit(val)
        super().mousePressEvent(e)


class MainWindow(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1280, 760)
        self.engine = AudioEngine()
        self.db = LibraryDB(data_dir() / "library.db")
        self.lib_tracks = []
        self.playlists: list[Playlist] = []
        self.playing_playlist = None
        self.playing_track = None
        self.queue = []          # [(playlist, track)]
        self.history = []
        self.stop_after = False
        self.order = self.s["order"] if self.s["order"] in ORDER_KEYS else "default"
        self._loaders = set()
        self._scanner = None
        self._seeking = False
        self._quitting = False
        self._save_timer = QTimer(self, singleShot=True, interval=1500)
        self._save_timer.timeout.connect(self.save_playlists)
        self.ghk = GlobalHotkeys()
        self._ghk_hwnd = None

        self._apply_engine_settings(restart=False)
        self._build_ui()
        self._build_actions()
        self._build_menus()
        self._build_tray()
        self.load_playlists()
        self._restore_state()
        self.reload_library()
        if self.s["scan_on_start"] and self.s["library_folders"]:
            QTimer.singleShot(1500, self.rescan_library)

        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

        self._shell_paths = []
        self._shell_timer = QTimer(self, singleShot=True, interval=400)
        self._shell_timer.timeout.connect(self._flush_shell_paths)
        self._pending_update = None
        self._restart_after_update = False
        self._checker = None
        self._update_timer = QTimer(self, interval=6 * 3600 * 1000)
        self._update_timer.timeout.connect(lambda: self.check_updates(silent=True))
        if self.s.get("auto_update", True):
            QTimer.singleShot(5000, lambda: self.check_updates(silent=True))
            self._update_timer.start()

    # ================= 화면 구성 =================
    def _build_ui(self):
        st = self.style()
        tb = QToolBar("재생")
        tb.setMovable(False)
        tb.setObjectName("transport")
        self.addToolBar(tb)
        self.tb = tb
        self.btn_actions = {}
        for aid, icon, tip in [("stop", QStyle.SP_MediaStop, "정지"),
                               ("play_pause", QStyle.SP_MediaPlay, "재생 / 일시정지"),
                               ("prev", QStyle.SP_MediaSkipBackward, "이전 곡"),
                               ("next", QStyle.SP_MediaSkipForward, "다음 곡")]:
            a = QAction(st.standardIcon(icon), tip, self)
            tb.addAction(a)
            self.btn_actions[aid] = a
        self.order_combo = QComboBox()
        self.order_combo.addItems([n for _, n in ORDERS])
        self.order_combo.setCurrentIndex(ORDER_KEYS.index(self.order))
        self.order_combo.setToolTip("재생 순서 (Ctrl+R)")
        self.order_combo.currentIndexChanged.connect(lambda i: self.set_order(ORDER_KEYS[i]))
        tb.addWidget(self.order_combo)
        tb.addSeparator()
        self.seek = ClickSlider(Qt.Horizontal)
        self.seek.setRange(0, 1000)
        self.seek.setEnabled(False)
        self.seek.sliderPressed.connect(lambda: setattr(self, "_seeking", True))
        self.seek.sliderReleased.connect(self._seek_released)
        self.seek.jumped.connect(self._seek_to_value)
        self.seek.sliderMoved.connect(self._seek_preview)
        tb.addWidget(self.seek)
        self.time_label = QLabel(" 0:00 / 0:00 ")
        self.time_label.setMinimumWidth(110)
        self.time_label.setAlignment(Qt.AlignCenter)
        tb.addWidget(self.time_label)
        tb.addSeparator()
        self.vol_icon = QAction(st.standardIcon(QStyle.SP_MediaVolume), "음소거 (Ctrl+M)", self)
        self.vol_icon.triggered.connect(self.toggle_mute)
        tb.addAction(self.vol_icon)
        self.vol = ClickSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(120)
        self.vol.setValue(int(self.s["volume"]))
        self.vol.valueChanged.connect(self._volume_changed)
        tb.addWidget(self.vol)
        self._volume_changed(self.vol.value())
        spacer = QWidget()
        spacer.setFixedWidth(8)
        tb.addWidget(spacer)
        self.lyrics_btn = QAction("가사", self)
        self.lyrics_btn.setToolTip("가사 창 (Ctrl+Shift+L)")
        self.lyrics_btn.setCheckable(True)
        tb.addAction(self.lyrics_btn)
        self.update_btn = QAction("업데이트 확인", self)
        self.update_btn.setToolTip("새 버전 확인")
        self.update_btn.triggered.connect(self._update_button)
        tb.addAction(self.update_btn)

        # 가운데
        self.splitter = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 0, 6)
        lsplit = QSplitter(Qt.Vertical)
        self.libpanel = LibraryPanel(self.s["library_view"])
        self.libpanel.sendTracks.connect(self._library_send)
        self.libpanel.editTags.connect(self.edit_tags)
        self.libpanel.rescanRequested.connect(self.rescan_library)
        self.libpanel.configureRequested.connect(lambda: self.open_preferences(tab=2))
        self.libpanel.view_combo.currentIndexChanged.connect(lambda i: self._set_setting("library_view", i))
        self.nowpanel = NowPlayingPanel()
        lsplit.addWidget(self.libpanel)
        lsplit.addWidget(self.nowpanel)
        lsplit.setStretchFactor(0, 3)
        lsplit.setStretchFactor(1, 2)
        lv.addWidget(lsplit)
        self.left = left
        self.splitter.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 6, 6, 6)
        fl = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("재생목록에서 찾기 (Ctrl+F) — 제목·아티스트·앨범·장르")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.filter_edit.returnPressed.connect(self._filter_enter)
        self.filter_edit.installEventFilter(self)
        fl.addWidget(self.filter_edit)
        rv.addLayout(fl)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_playlist)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabBar().tabMoved.connect(self._tab_moved)
        self.tabs.tabBarDoubleClicked.connect(self._tab_double)
        self.tabs.tabBar().setContextMenuPolicy(Qt.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self._tab_menu)
        rv.addWidget(self.tabs, 1)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setSizes([300, 980])
        self.setCentralWidget(self.splitter)
        self.lyrics = LyricsPanel(self.s)
        self.lyrics.seekRequested.connect(lambda t: self.engine.seek(t) if self.playing_track is not None else None)
        self.lyrics_dock = QDockWidget("가사", self)
        self.lyrics_dock.setObjectName("lyrics_dock")
        self.lyrics_dock.setWidget(self.lyrics)
        self.lyrics_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.RightDockWidgetArea, self.lyrics_dock)
        self.lyrics_dock.hide()
        self.lyrics_dock.visibilityChanged.connect(self._lyrics_visibility)
        self.left.setVisible(self.s["show_library"])

        sb = self.statusBar()
        self.tech_label = QLabel("")
        self.out_label = QLabel("")
        self.total_label = QLabel("")
        sb.addPermanentWidget(self.tech_label)
        sb.addPermanentWidget(self.out_label)
        sb.addPermanentWidget(self.total_label)

    def _build_actions(self):
        handlers = {
            "play_pause": self.play_pause, "stop": self.stop, "next": self.next_track,
            "prev": self.prev_track, "seek_fwd": lambda: self.seek_relative(5),
            "seek_back": lambda: self.seek_relative(-5), "vol_up": lambda: self.vol.setValue(self.vol.value() + 5),
            "vol_down": lambda: self.vol.setValue(self.vol.value() - 5), "mute": self.toggle_mute,
            "cycle_order": self.cycle_order, "stop_after": self.toggle_stop_after,
            "random_track": self.play_random, "enqueue": self.enqueue_selected,
            "toggle_window": self.toggle_window, "goto_playing": self.goto_playing,
            "open_files": self.open_files, "add_folder": self.add_folder,
            "new_playlist": lambda: self.new_playlist(), "close_playlist": lambda: self.close_playlist(self.tabs.currentIndex()),
            "rename_playlist": lambda: self.rename_playlist(self.tabs.currentIndex()),
            "next_playlist": lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % max(1, self.tabs.count())),
            "prev_playlist": lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % max(1, self.tabs.count())),
            "find": self.focus_filter, "find_library": self.focus_library_search,
            "properties": self.edit_selected_tags, "remove": self.remove_selected, "crop": self.crop_selected,
            "toggle_library": self.toggle_library, "rescan": self.rescan_library,
            "toggle_lyrics": self.toggle_lyrics,
            "always_on_top": self.toggle_on_top, "preferences": self.open_preferences,
            "shortcuts_help": lambda: ShortcutsDialog(self.s, self).exec(),
        }
        self.handlers = handlers
        self.acts = {}
        for aid, name, _, _ in ACTIONS:
            a = QAction(name, self)
            a.triggered.connect(lambda checked=False, f=handlers[aid]: f())
            self.addAction(a)
            self.acts[aid] = a
        for aid in ("stop_after", "toggle_library", "always_on_top", "toggle_lyrics"):
            self.acts[aid].setCheckable(True)
        self.acts["toggle_library"].setChecked(self.s["show_library"])
        self.acts["always_on_top"].setChecked(self.s["always_on_top"])
        for aid, a in self.btn_actions.items():
            a.triggered.connect(lambda checked=False, f=handlers[aid]: f())
        self.lyrics_btn.triggered.connect(lambda checked=False: self.toggle_lyrics())
        # 숫자 키: 곡의 n0% 지점
        self._num_shortcuts = []
        for n in range(10):
            sc = QShortcut(QKeySequence(str(n)), self)
            sc.activated.connect(lambda n=n: self.seek_fraction(n / 10))
            self._num_shortcuts.append(sc)
        self.apply_local_shortcuts()

    def apply_local_shortcuts(self):
        for aid, a in self.acts.items():
            a.setShortcut(QKeySequence(local_shortcut(self.s, aid)))
            a.setShortcutContext(Qt.WindowShortcut)
        for aid, a in self.btn_actions.items():
            k = local_shortcut(self.s, aid)
            a.setToolTip(f"{self.acts[aid].text()} ({QKeySequence(k).toString(QKeySequence.NativeText)})" if k else self.acts[aid].text())

    def _build_menus(self):
        mb = self.menuBar()
        a = self.acts
        m = mb.addMenu("파일(&F)")
        for k in ("open_files", "add_folder"):
            m.addAction(a[k])
        m.addSeparator()
        m.addAction("재생목록 불러오기 (M3U)…", self.import_m3u)
        m.addAction("재생목록 저장 (M3U8)…", self.export_m3u)
        m.addSeparator()
        for k in ("new_playlist", "rename_playlist", "close_playlist"):
            m.addAction(a[k])
        m.addSeparator()
        m.addAction("종료", self.quit_app)
        m = mb.addMenu("편집(&E)")
        for k in ("find", "properties", "remove", "crop", "enqueue"):
            m.addAction(a[k])
        m.addAction("재생 대기열 비우기", self.clear_queue)
        m.addSeparator()
        sm = m.addMenu("정렬")
        for key in ("artist", "album", "title", "tracknumber", "date", "duration", "format"):
            label = dict(COLUMNS)[key] if key != "tracknumber" else "앨범/트랙 번호"
            sm.addAction(label, lambda key=key: self.sort_current(key))
        sm.addAction("무작위로 섞기", self.shuffle_current)
        m.addAction("중복 곡 제거", self.remove_duplicates)
        m.addAction("없는 파일 제거", self.remove_dead)
        m = mb.addMenu("보기(&V)")
        for k in ("toggle_library", "toggle_lyrics", "always_on_top", "goto_playing", "next_playlist", "prev_playlist"):
            m.addAction(a[k])
        m = mb.addMenu("재생(&P)")
        for k in ("play_pause", "stop", "prev", "next", "random_track", "seek_fwd", "seek_back"):
            m.addAction(a[k])
        m.addSeparator()
        om = m.addMenu("재생 순서")
        self.order_group = QActionGroup(self)
        self.order_acts = {}
        for key, name in ORDERS:
            oa = om.addAction(name, lambda key=key: self.set_order(key))
            oa.setCheckable(True)
            self.order_group.addAction(oa)
            self.order_acts[key] = oa
        self.order_acts[self.order].setChecked(True)
        om.addSeparator()
        om.addAction(a["cycle_order"])
        m.addAction(a["stop_after"])
        rm = m.addMenu("리플레이게인")
        self.rg_group = QActionGroup(self)
        self.rg_acts = {}
        for key, name in [("off", "사용 안 함"), ("track", "트랙 기준"), ("album", "앨범 기준")]:
            ra = rm.addAction(name, lambda key=key: self.set_rg(key))
            ra.setCheckable(True)
            self.rg_group.addAction(ra)
            self.rg_acts[key] = ra
        self.rg_acts.get(self.s["rg_mode"], self.rg_acts["off"]).setChecked(True)
        m.addSeparator()
        for k in ("vol_up", "vol_down", "mute"):
            m.addAction(a[k])
        m = mb.addMenu("라이브러리(&L)")
        m.addAction(a["find_library"])
        m.addAction(a["rescan"])
        m.addAction("음악 폴더 설정…", lambda: self.open_preferences(tab=2))
        m = mb.addMenu("도구(&T)")
        m.addAction(a["preferences"])
        m.addAction("기본 음악 앱으로 설정…", self.set_as_default_app)
        m = mb.addMenu("도움말(&H)")
        m.addAction(a["shortcuts_help"])
        m.addSeparator()
        m.addAction("업데이트 확인", lambda: self.check_updates(silent=False))
        self.apply_update_act = m.addAction("업데이트 적용하고 다시 시작", self.apply_update_now)
        self.apply_update_act.setVisible(False)
        m.addAction("soundwave 정보", lambda: QMessageBox.about(
            self, "soundwave", f"<b>soundwave {APP_VERSION}</b><br>foobar2000 스타일 음악 플레이어<br>"
            "디코딩: FFmpeg (PyAV) · 출력: PortAudio (WASAPI)<br>설정 폴더: " + str(data_dir()) +
            "<br>업데이트: github.com/hyean-dev/soundwave"))

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        m = QMenu()
        for k in ("play_pause", "stop", "prev", "next"):
            m.addAction(self.acts[k])
        m.addSeparator()
        m.addAction("창 보이기", self.show_window)
        m.addAction("종료", self.quit_app)
        self.tray.setContextMenu(m)
        self._tray_menu = m
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.toggle_window()
        elif reason == QSystemTrayIcon.MiddleClick:
            self.play_pause()

    # ================= 재생목록 =================
    def _make_tab(self, pl: Playlist, index=None):
        pl.model = PlaylistModel(pl, self)
        pl.proxy = PlaylistFilter()
        pl.proxy.setSourceModel(pl.model)
        pl.view = PlaylistView(pl)
        pl.view.setModel(pl.proxy)
        pl.view.default_widths()
        if self.s.get("header_state"):
            pl.view.horizontalHeader().restoreState(QByteArray.fromBase64(self.s["header_state"].encode()))
        self._apply_hidden_columns(pl.view)
        pl.view.activatedTrack.connect(lambda t, pl=pl: self.play_track(pl, t))
        pl.model.changed.connect(self._playlist_changed)
        pl.model.filesDropped.connect(lambda paths, row, pl=pl: self.load_paths(paths, pl, row))
        pl.view.setContextMenuPolicy(Qt.CustomContextMenu)
        pl.view.customContextMenuRequested.connect(lambda pos, pl=pl: self._playlist_menu(pl, pos))
        h = pl.view.horizontalHeader()
        h.setContextMenuPolicy(Qt.CustomContextMenu)
        h.customContextMenuRequested.connect(lambda pos, pl=pl: self._header_menu(pl, pos))
        h.sectionClicked.connect(lambda col, pl=pl: self._header_clicked(pl, col))
        if index is None:
            self.playlists.append(pl)
            self.tabs.addTab(pl.view, pl.name)
        else:
            self.playlists.insert(index, pl)
            self.tabs.insertTab(index, pl.view, pl.name)
        return pl

    def _apply_hidden_columns(self, view):
        hidden = set(self.s.get("hidden_columns", []))
        for i, (k, _) in enumerate(COLUMNS):
            view.setColumnHidden(i, k in hidden)

    def _header_menu(self, pl, pos):
        m = QMenu(self)
        hidden = set(self.s.get("hidden_columns", []))
        for k, label in COLUMNS:
            if k == "title":
                continue
            act = m.addAction(label or "재생 표시")
            act.setCheckable(True)
            act.setChecked(k not in hidden)
            act.toggled.connect(lambda on, k=k: self._toggle_column(k, on))
        m.exec(pl.view.horizontalHeader().mapToGlobal(pos))

    def _toggle_column(self, key, on):
        hidden = set(self.s.get("hidden_columns", []))
        (hidden.discard if on else hidden.add)(key)
        self._set_setting("hidden_columns", sorted(hidden))
        for pl in self.playlists:
            self._apply_hidden_columns(pl.view)

    def _header_clicked(self, pl, col):
        last = getattr(pl, "_sort", (None, Qt.DescendingOrder))
        order = Qt.DescendingOrder if last == (col, Qt.AscendingOrder) else Qt.AscendingOrder
        pl._sort = (col, order)
        pl.model.sort(col, order)

    def current_playlist(self):
        i = self.tabs.currentIndex()
        return self.playlists[i] if 0 <= i < len(self.playlists) else None

    def new_playlist(self, name=None, tracks=None, select=True):
        if name is None:
            n = 1
            names = {p.name for p in self.playlists}
            while f"새 재생목록 {n}" in names:
                n += 1
            name = f"새 재생목록 {n}"
        pl = self._make_tab(Playlist(name, tracks or []))
        if select:
            self.tabs.setCurrentIndex(len(self.playlists) - 1)
        self._playlist_changed()
        return pl

    def playlist_by_name(self, name, create=True):
        for pl in self.playlists:
            if pl.name == name:
                return pl
        return self.new_playlist(name, select=False) if create else None

    def close_playlist(self, index):
        if not (0 <= index < len(self.playlists)):
            return
        pl = self.playlists[index]
        if len(pl.tracks) > 0:
            r = QMessageBox.question(self, "재생목록 닫기", f"'{pl.name}' 재생목록을 닫을까요? ({len(pl.tracks)}곡)")
            if r != QMessageBox.Yes:
                return
        self.tabs.removeTab(index)
        self.playlists.pop(index)
        if self.playing_playlist is pl:
            self.playing_playlist = None
        self.queue = [q for q in self.queue if q[0] is not pl]
        if not self.playlists:
            self.new_playlist("기본")
        self._playlist_changed()

    def rename_playlist(self, index):
        if not (0 <= index < len(self.playlists)):
            return
        pl = self.playlists[index]
        name, ok = QInputDialog.getText(self, "이름 바꾸기", "재생목록 이름:", text=pl.name)
        if ok and name.strip():
            pl.name = name.strip()
            self.tabs.setTabText(index, pl.name)
            self._playlist_changed()

    def _tab_moved(self, frm, to):
        self.playlists.insert(to, self.playlists.pop(frm))
        self._playlist_changed()

    def _tab_double(self, index):
        if index < 0:
            self.new_playlist()
        else:
            self.rename_playlist(index)

    def _tab_menu(self, pos):
        idx = self.tabs.tabBar().tabAt(pos)
        m = QMenu(self)
        m.addAction("새 재생목록", lambda: self.new_playlist())
        if idx >= 0:
            m.addAction("이름 바꾸기", lambda: self.rename_playlist(idx))
            m.addAction("닫기", lambda: self.close_playlist(idx))
            m.addAction("M3U8로 저장…", lambda: self.export_m3u(self.playlists[idx]))
        m.exec(self.tabs.tabBar().mapToGlobal(pos))

    def _tab_changed(self, i):
        for j, pl in enumerate(self.playlists):
            if pl.proxy is not None:
                pl.proxy.set_text(self.filter_edit.text() if j == i else "")
        self._update_total()

    def _apply_filter(self, text):
        pl = self.current_playlist()
        if pl:
            pl.proxy.set_text(text)

    def _filter_enter(self):
        pl = self.current_playlist()
        if pl and pl.proxy.rowCount():
            t = pl.proxy.index(0, 0).data(Qt.UserRole)
            self.play_track(pl, t)

    def eventFilter(self, obj, e):
        if obj is self.filter_edit and e.type() == QEvent.KeyPress:
            if e.key() == Qt.Key_Escape:
                self.filter_edit.clear()
                pl = self.current_playlist()
                if pl:
                    pl.view.setFocus()
                return True
            if e.key() == Qt.Key_Down:
                pl = self.current_playlist()
                if pl:
                    pl.view.setFocus()
                    if pl.proxy.rowCount():
                        pl.view.selectRow(0)
                return True
        return super().eventFilter(obj, e)

    def _playlist_changed(self):
        self._update_total()
        if self.playing_track is not None:
            self._prepare_next()
        self._save_timer.start()

    def _update_total(self):
        pl = self.current_playlist()
        if not pl:
            self.total_label.setText("")
            return
        dur = sum(t.duration for t in pl.tracks)
        self.total_label.setText(f"{len(pl.tracks)}곡 · {fmt_time(dur)}")

    def _playlist_menu(self, pl, pos):
        tracks = pl.view.selected_tracks()
        m = QMenu(self)
        if tracks:
            m.addAction("재생", lambda: self.play_track(pl, tracks[0]))
            m.addAction(self.acts["enqueue"])
            m.addAction(self.acts["properties"])
            m.addAction("탐색기에서 열기", lambda: self.reveal(tracks[0].path))
            sm = m.addMenu("보내기")
            sm.addAction("새 재생목록", lambda: self.new_playlist(tracks=[Track.from_dict(t.to_dict()) for t in tracks]))
            for other in self.playlists:
                if other is not pl:
                    sm.addAction(other.name, lambda o=other: o.model.insert_tracks([Track.from_dict(t.to_dict()) for t in tracks]))
            m.addSeparator()
            m.addAction(self.acts["remove"])
            m.addAction(self.acts["crop"])
            m.addSeparator()
        m.addAction(self.acts["open_files"])
        m.addAction(self.acts["add_folder"])
        m.exec(pl.view.viewport().mapToGlobal(pos))

    def reveal(self, path):
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            subprocess.Popen(["xdg-open", str(Path(path).parent)])

    # ---- 곡 넣기
    def open_files(self):
        exts = " ".join(f"*{e}" for e in sorted(AUDIO_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "파일 열기", self.s.get("last_dir", ""),
                                                f"오디오 파일 ({exts});;모든 파일 (*)")
        if files:
            self._set_setting("last_dir", str(Path(files[0]).parent))
            self.load_paths(files, self.current_playlist())

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "폴더 추가", self.s.get("last_dir", ""))
        if d:
            self._set_setting("last_dir", d)
            self.load_paths([d], self.current_playlist())

    def load_paths(self, paths, pl=None, row=-1, play=False):
        pl = pl or self.current_playlist() or self.new_playlist("기본")
        m3u = [p for p in paths if p.lower().endswith((".m3u", ".m3u8"))]
        paths = [p for p in paths if p not in m3u]
        for p in m3u:
            paths.extend(self._read_m3u(p))
        if not paths:
            return
        self.statusBar().showMessage("곡 정보를 읽는 중…")
        cache = {t.path: t for t in self.lib_tracks}
        loader = TrackLoader(paths, (pl, row, play), cache, self)
        loader.loaded.connect(self._paths_loaded)
        loader.finished.connect(lambda l=loader: self._loaders.discard(l))
        self._loaders.add(loader)
        loader.start()

    def _paths_loaded(self, tracks, req):
        pl, row, play = req
        self.statusBar().showMessage(f"{len(tracks)}곡 추가", 3000)
        if pl not in self.playlists or not tracks:
            return
        pl.model.insert_tracks(tracks, row)
        if play:
            self.tabs.setCurrentIndex(self.playlists.index(pl))
            self.play_track(pl, tracks[0])

    def _library_send(self, tracks, mode):
        copies = [Track.from_dict(t.to_dict()) for t in tracks]
        if mode == "add":
            pl = self.current_playlist() or self.new_playlist("기본")
            pl.model.insert_tracks(copies)
            return
        if mode == "new":
            self.new_playlist(tracks=copies)
            return
        pl = self.playlist_by_name("라이브러리 선택")
        pl.model.replace_tracks(copies)
        pl.shuffle = []
        self.tabs.setCurrentIndex(self.playlists.index(pl))
        if copies:
            first = copies[0]
            if self.order in ("shuffle", "random") and len(copies) > 1:
                first = random.choice(copies)
            self.play_track(pl, first)

    # ---- 편집
    def _focused_context(self):
        """(출처, 곡 목록) — 라이브러리 트리에 포커스가 있으면 라이브러리 선택."""
        if self.libpanel.tree.hasFocus():
            return "library", self.libpanel.selected_tracks()
        pl = self.current_playlist()
        return "playlist", (pl.view.selected_tracks() if pl else [])

    def remove_selected(self):
        src, _ = self._focused_context()
        pl = self.current_playlist()
        if src != "playlist" or not pl:
            return
        rows = pl.view.selected_source_rows()
        if not rows:
            return
        removed = {id(pl.tracks[r]) for r in rows}
        self.queue = [q for q in self.queue if id(q[1]) not in removed]
        nxt = min(rows[0], len(pl.tracks) - len(rows) - 1)
        pl.model.remove_rows(rows)
        if nxt >= 0:
            pl.view.select_source_rows([nxt], scroll=False)

    def crop_selected(self):
        pl = self.current_playlist()
        if not pl:
            return
        keep = set(pl.view.selected_source_rows())
        if keep:
            pl.model.remove_rows([r for r in range(len(pl.tracks)) if r not in keep])

    def sort_current(self, key):
        pl = self.current_playlist()
        if pl:
            pl.model.sort(COL_INDEX[key], Qt.AscendingOrder)

    def shuffle_current(self):
        pl = self.current_playlist()
        if pl:
            tr = pl.tracks[:]
            random.shuffle(tr)
            pl.model.replace_tracks(tr)

    def remove_duplicates(self):
        pl = self.current_playlist()
        if not pl:
            return
        seen, rows = set(), []
        for i, t in enumerate(pl.tracks):
            k = os.path.normcase(t.path)
            if k in seen:
                rows.append(i)
            seen.add(k)
        pl.model.remove_rows(rows)
        self.statusBar().showMessage(f"중복 {len(rows)}곡 제거", 3000)

    def remove_dead(self):
        pl = self.current_playlist()
        if not pl:
            return
        rows = [i for i, t in enumerate(pl.tracks) if not os.path.exists(t.path)]
        pl.model.remove_rows(rows)
        self.statusBar().showMessage(f"없는 파일 {len(rows)}곡 제거", 3000)

    def edit_selected_tags(self):
        _, tracks = self._focused_context()
        if not tracks and self.playing_track is not None:
            tracks = [self.playing_track]
        if tracks:
            self.edit_tags(tracks)

    def edit_tags(self, tracks):
        dlg = TagEditorDialog(tracks, self)
        if dlg.exec() != TagEditorDialog.Accepted:
            return
        changes = dlg.changes()
        if not changes:
            return
        errors, done = [], []
        paths = {}
        for t in tracks:
            paths.setdefault(t.path, []).append(t)
        for path in paths:
            try:
                write_tags(path, changes)
                done.append(path)
            except TagError as e:
                errors.append(f"{Path(path).name}: {e}")
        # 같은 파일을 가리키는 모든 항목(재생목록·라이브러리) 갱신
        fresh = {p: read_track(p) for p in done}
        updated = []
        for pl in self.playlists:
            ch = []
            for t in pl.tracks:
                if t.path in fresh:
                    t.update_from(fresh[t.path])
                    ch.append(t)
            if ch:
                pl.model.refresh_rows(ch)
                updated.extend(ch)
        lib_paths = {t.path for t in self.lib_tracks}
        self.db.upsert([fresh[p] for p in fresh if p in lib_paths])
        for t in self.lib_tracks:
            if t.path in fresh:
                t.update_from(fresh[t.path])
        if fresh:
            self.libpanel.rebuild()
            self._save_timer.start()
            if self.playing_track is not None and self.playing_track.path in fresh:
                self._show_now_playing(self.playing_track)
        if errors:
            QMessageBox.warning(self, "태그 저장 실패", "\n".join(errors[:20]))
        else:
            self.statusBar().showMessage(f"{len(done)}개 파일 태그 저장", 3000)

    # ---- M3U
    def _read_m3u(self, path):
        raw = Path(path).read_bytes()
        for enc in ("utf-8-sig", "cp949", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        base = Path(path).parent
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            p = Path(line)
            if not p.is_absolute():
                p = base / p
            out.append(str(p))
        return out

    def import_m3u(self):
        f, _ = QFileDialog.getOpenFileName(self, "재생목록 불러오기", self.s.get("last_dir", ""), "재생목록 (*.m3u *.m3u8)")
        if f:
            pl = self.new_playlist(Path(f).stem)
            self.load_paths(self._read_m3u(f), pl)

    def export_m3u(self, pl=None):
        pl = pl or self.current_playlist()
        if not pl:
            return
        f, _ = QFileDialog.getSaveFileName(self, "재생목록 저장", str(Path(self.s.get("last_dir", "")) / f"{pl.name}.m3u8"), "M3U8 (*.m3u8)")
        if not f:
            return
        lines = ["#EXTM3U"]
        for t in pl.tracks:
            lines.append(f"#EXTINF:{int(t.duration)},{t.display_artist} - {t.title}")
            lines.append(t.path)
        Path(f).write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.statusBar().showMessage("재생목록 저장 완료", 3000)

    # ---- 저장/복원
    def save_playlists(self):
        data = {
            "active": self.tabs.currentIndex(),
            "playlists": [{"name": pl.name, "tracks": [t.to_dict() for t in pl.tracks]} for pl in self.playlists],
        }
        if self.playing_track is not None and self.playing_playlist in self.playlists:
            data["last"] = {"playlist": self.playlists.index(self.playing_playlist),
                            "row": index_of(self.playing_playlist.tracks, self.playing_track)}
        path = data_dir() / "playlists.json"
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass

    def load_playlists(self):
        data = {}
        try:
            data = json.loads((data_dir() / "playlists.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        for p in data.get("playlists", []):
            self._make_tab(Playlist(p.get("name", "재생목록"), [Track.from_dict(t) for t in p.get("tracks", [])]))
        if not self.playlists:
            self._make_tab(Playlist("기본"))
        a = data.get("active", 0)
        if 0 <= a < len(self.playlists):
            self.tabs.setCurrentIndex(a)
        last = data.get("last")
        if last:
            try:
                pl = self.playlists[last["playlist"]]
                if 0 <= last["row"] < len(pl.tracks):
                    pl.view.select_source_rows([last["row"]])
            except (IndexError, KeyError, TypeError):
                pass
        self._update_total()

    def _restore_state(self):
        if self.s.get("window_geometry"):
            self.restoreGeometry(QByteArray.fromBase64(self.s["window_geometry"].encode()))
        if self.s.get("splitter_state"):
            self.splitter.restoreState(QByteArray.fromBase64(self.s["splitter_state"].encode()))
        if self.s.get("main_state"):
            self.restoreState(QByteArray.fromBase64(self.s["main_state"].encode()))
        if self.s["always_on_top"]:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, True)

    def _save_state(self):
        self.s["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.s["splitter_state"] = bytes(self.splitter.saveState().toBase64()).decode()
        self.s["main_state"] = bytes(self.saveState().toBase64()).decode()
        pl = self.current_playlist()
        if pl:
            self.s["header_state"] = bytes(pl.view.horizontalHeader().saveState().toBase64()).decode()
        self.s["volume"] = self.vol.value()
        self.s.save()

    def _set_setting(self, k, v):
        self.s[k] = v
        self.s.save()

    # ================= 라이브러리 =================
    def reload_library(self):
        self.lib_tracks = self.db.load_all()
        self.libpanel.set_tracks(self.lib_tracks, bool(self.s["library_folders"]))
        self.libpanel.status.setText(f"{len(self.lib_tracks)}곡")

    def rescan_library(self):
        if self._scanner is not None and self._scanner.isRunning():
            return
        if not self.s["library_folders"]:
            self.open_preferences(tab=2)
            return
        sc = LibraryScanner(str(data_dir() / "library.db"), self.s["library_folders"], self)
        sc.progress.connect(lambda i, n: self.libpanel.status.setText(f"스캔 중… {i}/{n}"))
        sc.done.connect(self._scan_done)
        self._scanner = sc
        self.libpanel.status.setText("스캔 중…")
        sc.start()

    def _scan_done(self, updated, removed):
        self.reload_library()
        self.libpanel.status.setText(f"{len(self.lib_tracks)}곡 · 갱신 {updated} · 삭제 {removed}")

    def focus_library_search(self):
        if not self.left.isVisible():
            self.toggle_library()
        self.libpanel.search.setFocus()
        self.libpanel.search.selectAll()

    def focus_filter(self):
        self.filter_edit.setFocus()
        self.filter_edit.selectAll()

    def toggle_lyrics(self):
        self.lyrics_dock.setVisible(not self.lyrics_dock.isVisible())

    def _lyrics_visibility(self, visible):
        self.acts["toggle_lyrics"].setChecked(visible)
        self.lyrics_btn.setChecked(visible)
        if visible:
            self.lyrics.set_track(self.playing_track)

    def toggle_library(self):
        on = not self.left.isVisible()
        self.left.setVisible(on)
        self.acts["toggle_library"].setChecked(on)
        self._set_setting("show_library", on)

    # ================= 재생 =================
    def queue_position(self, t):
        for i, (_, qt) in enumerate(self.queue, 1):
            if qt is t:
                return i
        return 0

    def play_track(self, pl, track, start=0.0):
        tried = 0
        while track is not None and tried < 50:
            self.playing_playlist = pl
            if self.engine.play(track, start):
                return True
            tried += 1
            start = 0.0
            nxt = self._compute_next(manual=False, from_track=track, pl=pl, use_queue=False)
            track = nxt[1] if nxt else None
        self.stop()
        return False

    def play_pause(self):
        st = self.engine.state
        if st == "playing":
            self.engine.pause()
            self._refresh_playing_marks()
        elif st == "paused":
            self.engine.resume()
            self._refresh_playing_marks()
        else:
            pl = self.current_playlist()
            if not pl or not pl.tracks:
                return
            sel = pl.view.selected_tracks()
            idx = pl.view.currentIndex()
            t = sel[0] if sel else (idx.data(Qt.UserRole) if idx.isValid() else None)
            if t is None:
                t = pl.tracks[0] if self.order not in ("shuffle", "random") else random.choice(pl.tracks)
            self.play_track(pl, t)
        self._update_play_icon()

    def stop(self):
        self.engine.stop()
        old = self.playing_track
        self.playing_track = None
        self.stop_after = False
        self.acts["stop_after"].setChecked(False)
        self._refresh_playing_marks([old] if old else None)
        self.setWindowTitle(APP_NAME)
        if self.tray:
            self.tray.setToolTip(APP_NAME)
        self.seek.setEnabled(False)
        self.seek.setValue(0)
        self.time_label.setText(" 0:00 / 0:00 ")
        self.tech_label.setText("")
        self.out_label.setText("")
        self.lyrics.set_track(None)
        self._update_play_icon()

    def next_track(self):
        nxt = self._compute_next(manual=True)
        if nxt:
            self.play_track(*nxt)

    def prev_track(self):
        cur = self.playing_track
        if self.order in ("shuffle", "random") and len(self.history) > 1:
            self.history.pop()                      # 지금 곡
            t = self.history.pop()
            pl = self._playlist_containing(t) or self.playing_playlist
            if pl:
                self.play_track(pl, t)
            return
        pl = self.playing_playlist or self.current_playlist()
        if not pl or not pl.tracks:
            return
        i = index_of(pl.tracks, cur) if cur else 0
        if i <= 0:
            if self.order == "repeat_playlist":
                self.play_track(pl, pl.tracks[-1])
            elif cur is not None:
                self.engine.seek(0)
            return
        self.play_track(pl, pl.tracks[i - 1])

    def play_random(self):
        pl = self.current_playlist()
        if pl and pl.tracks:
            self.play_track(pl, random.choice(pl.tracks))

    def _playlist_containing(self, t):
        for pl in self.playlists:
            if index_of(pl.tracks, t) >= 0:
                return pl
        return None

    def _compute_next(self, manual, from_track=None, pl=None, use_queue=True):
        if use_queue and self.queue:
            q = self.queue[0]
            if q[1] is not from_track:
                return q
        pl = pl or self.playing_playlist or self.current_playlist()
        if not pl or not pl.tracks:
            return None
        cur = from_track if from_track is not None else self.playing_track
        items = pl.tracks
        i = index_of(items, cur) if cur is not None else -1
        o = self.order
        if o == "repeat_track" and not manual and i >= 0:
            return pl, cur
        if o == "shuffle":
            return pl, pl.next_shuffled(cur)
        if o == "random":
            if len(items) == 1:
                return pl, items[0]
            choices = [t for t in items if t is not cur]
            return pl, random.choice(choices)
        if o == "repeat_playlist":
            return pl, items[(i + 1) % len(items)]
        if i + 1 < len(items):
            return pl, items[i + 1]
        return None

    def _prepare_next(self):
        if self.stop_after:
            self.engine.set_next(None)
            return
        nxt = self._compute_next(manual=False)
        self.engine.set_next(nxt[1] if nxt else None)

    def _tick(self):
        while True:
            try:
                ev = self.engine.events.get_nowait()
            except queue.Empty:
                break
            kind = ev[0]
            if kind == "track":
                self._on_track_started(ev[1])
            elif kind == "ended":
                self._on_ended(ev[1])
            elif kind == "error":
                self.statusBar().showMessage(f"재생 실패: {Path(ev[1].path).name} — {ev[2]}", 8000)
            elif kind == "warning":
                self.statusBar().showMessage(ev[1], 8000)
        if self.playing_track is not None:
            pos, dur = self.engine.position(), self.engine.duration
            if not self._seeking:
                if dur > 0:
                    self.seek.setValue(int(min(1.0, pos / dur) * 1000))
                self.time_label.setText(f" {fmt_time(pos)} / {fmt_time(dur)} ")
            if self.lyrics_dock.isVisible():
                self.lyrics.update_position(pos)

    def _on_track_started(self, track):
        old = self.playing_track
        if self.queue and self.queue[0][1] is track:
            self.playing_playlist = self.queue.pop(0)[0]
        elif self.playing_playlist is None or index_of(self.playing_playlist.tracks, track) < 0:
            self.playing_playlist = self._playlist_containing(track) or self.playing_playlist
        self.playing_track = track
        self.history.append(track)
        del self.history[:-500]
        self._refresh_playing_marks([old, track] if old else None)
        self._show_now_playing(track)
        if self.lyrics_dock.isVisible():
            self.lyrics.set_track(track)
        self.seek.setEnabled(True)
        self._update_play_icon()
        self._prepare_next()
        pl = self.playing_playlist
        if self.s["follow_playback"] and pl is not None and pl.view is not None:
            r = index_of(pl.tracks, track)
            if r >= 0 and (not pl.view.hasFocus() or len(pl.view.selected_source_rows()) <= 1):
                pl.view.select_source_rows([r])
        if self.tray and self.s["notify_on_track"] and not self.isVisible():
            self.tray.showMessage(track.title, " · ".join(x for x in [track.display_artist, track.album] if x),
                                  app_icon(), 3000)

    def _on_ended(self, info):
        if self.stop_after:
            self.stop()
            return
        if info is None:
            nxt = self._compute_next(manual=False)
            if nxt:
                self.play_track(*nxt)
            else:
                self.stop()
        elif info[0] == "play":
            t = info[1]
            pl = self.queue[0][0] if self.queue and self.queue[0][1] is t else self.playing_playlist
            self.play_track(pl, t)
        elif info[0] == "skip":
            nxt = self._compute_next(manual=False, from_track=info[1])
            if nxt:
                self.play_track(*nxt)
            else:
                self.stop()

    def _show_now_playing(self, t):
        artist = t.display_artist
        self.setWindowTitle(f"{artist} - {t.title}  [{APP_NAME}]" if artist else f"{t.title}  [{APP_NAME}]")
        if self.tray:
            self.tray.setToolTip(f"{artist} - {t.title}"[:120] if artist else t.title[:120])
        try:
            cover = get_cover(t.path)
        except Exception:
            cover = None
        self.nowpanel.set_track(t, cover)
        ch = {1: "모노", 2: "스테레오"}.get(t.channels, f"{t.channels}ch" if t.channels else "")
        parts = [t.format, f"{t.samplerate/1000:g} kHz" if t.samplerate else "",
                 f"{t.bits} bit" if t.bits else "", f"{t.bitrate} kbps" if t.bitrate else "", ch]
        rg = self.engine.rg_gain(t)
        if self.engine.rg_mode != "off":
            parts.append(f"RG {20*math.log10(rg):+.1f} dB" if rg != 1.0 else "RG 없음")
        self.tech_label.setText("  |  ".join(p for p in parts if p))
        self.out_label.setText(self.engine.output_info + "  ")

    def _refresh_playing_marks(self, tracks=None):
        tracks = tracks or ([self.playing_track] if self.playing_track else [])
        for pl in self.playlists:
            if tracks:
                pl.model.refresh_rows([t for t in tracks if t is not None])
            pl.view.viewport().update()

    def _update_play_icon(self):
        icon = QStyle.SP_MediaPause if self.engine.state == "playing" else QStyle.SP_MediaPlay
        self.btn_actions["play_pause"].setIcon(self.style().standardIcon(icon))

    def goto_playing(self):
        pl, t = self.playing_playlist, self.playing_track
        if pl is None or t is None or pl not in self.playlists:
            return
        self.tabs.setCurrentIndex(self.playlists.index(pl))
        if pl.proxy.active:
            self.filter_edit.clear()
        r = index_of(pl.tracks, t)
        if r >= 0:
            pl.view.select_source_rows([r])
            pl.view.setFocus()

    def enqueue_selected(self):
        src, tracks = self._focused_context()
        if src == "library":
            pl = self.current_playlist() or self.new_playlist("기본")
            copies = [Track.from_dict(t.to_dict()) for t in tracks]
            pl.model.insert_tracks(copies)
            tracks = copies
        else:
            pl = self.current_playlist()
        for t in tracks:
            self.queue.append((pl, t))
        self._refresh_playing_marks(tracks)
        if tracks:
            self.statusBar().showMessage(f"대기열 {len(self.queue)}곡", 3000)
        if self.engine.state == "stopped" and tracks:
            first = self.queue[0]
            self.play_track(*first)
        else:
            self._prepare_next()

    def clear_queue(self):
        old = [t for _, t in self.queue]
        self.queue.clear()
        self._refresh_playing_marks(old)
        self._prepare_next()

    # ---- 탐색/볼륨/순서
    def seek_relative(self, d):
        if self.playing_track is not None:
            self.engine.seek(self.engine.position() + d)

    def seek_fraction(self, f):
        if self.playing_track is not None and self.engine.duration:
            self.engine.seek(self.engine.duration * f)

    def _seek_preview(self, v):
        if self.engine.duration:
            self.time_label.setText(f" {fmt_time(self.engine.duration * v / 1000)} / {fmt_time(self.engine.duration)} ")

    def _seek_released(self):
        self._seeking = False
        self._seek_to_value(self.seek.value())

    def _seek_to_value(self, v):
        if self.playing_track is not None and self.engine.duration and not self.seek.isSliderDown():
            self.engine.seek(self.engine.duration * v / 1000)

    def _volume_changed(self, v):
        gain = (v / 100) ** 2
        self.engine.volume = gain
        db = 20 * math.log10(gain) if gain > 0 else -math.inf
        self.vol.setToolTip(f"볼륨 {v}% ({db:.1f} dB)" if gain > 0 else "볼륨 0%")
        self.s["volume"] = v
        if hasattr(self, "_vol_save"):
            self._vol_save.start()
        else:
            self._vol_save = QTimer(self, singleShot=True, interval=800)
            self._vol_save.timeout.connect(self.s.save)
            self._vol_save.start()
        self.statusBar().showMessage(f"볼륨 {v}%", 1200)

    def toggle_mute(self):
        self.engine.muted = not self.engine.muted
        icon = QStyle.SP_MediaVolumeMuted if self.engine.muted else QStyle.SP_MediaVolume
        self.vol_icon.setIcon(self.style().standardIcon(icon))
        self.statusBar().showMessage("음소거" if self.engine.muted else "음소거 해제", 1500)

    def set_order(self, key):
        self.order = key
        self._set_setting("order", key)
        i = ORDER_KEYS.index(key)
        if self.order_combo.currentIndex() != i:
            self.order_combo.blockSignals(True)
            self.order_combo.setCurrentIndex(i)
            self.order_combo.blockSignals(False)
        if hasattr(self, "order_acts"):
            self.order_acts[key].setChecked(True)
        for pl in self.playlists:
            pl.shuffle = []
        if self.playing_track is not None:
            self._prepare_next()
        self.statusBar().showMessage(f"재생 순서: {dict(ORDERS)[key]}", 2000)

    def cycle_order(self):
        self.set_order(ORDER_KEYS[(ORDER_KEYS.index(self.order) + 1) % len(ORDER_KEYS)])

    def toggle_stop_after(self):
        self.stop_after = not self.stop_after
        self.acts["stop_after"].setChecked(self.stop_after)
        self._prepare_next()
        self.statusBar().showMessage("현재 곡이 끝나면 정지" if self.stop_after else "계속 재생", 2000)

    def set_rg(self, mode):
        self._set_setting("rg_mode", mode)
        self._apply_engine_settings(restart=True)
        self.rg_acts[mode].setChecked(True)

    def _apply_engine_settings(self, restart):
        e = self.engine
        old = (e.device_label, e.exclusive, e.rg_mode, e.rg_preamp, e.rg_clip)
        e.device_label = self.s["output_device"]
        e.exclusive = bool(self.s["exclusive"])
        e.rg_mode = self.s["rg_mode"]
        e.rg_preamp = float(self.s["rg_preamp"])
        e.rg_clip = bool(self.s["rg_clip_prevent"])
        new = (e.device_label, e.exclusive, e.rg_mode, e.rg_preamp, e.rg_clip)
        if restart and old != new and self.playing_track is not None:
            e.reconfigure()

    # ---- 창
    def toggle_on_top(self):
        on = not bool(self.windowFlags() & Qt.WindowStaysOnTopHint)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.show()
        self.acts["always_on_top"].setChecked(on)
        self._set_setting("always_on_top", on)
        QTimer.singleShot(0, self.register_global_hotkeys)   # 창 핸들이 바뀜

    def show_window(self):
        self.show()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized() and self.isActiveWindow():
            self.hide()
        else:
            self.show_window()

    def open_preferences(self, tab=0):
        dlg = SettingsDialog(self.s, self)
        dlg.findChild(QTabWidget).setCurrentIndex(tab if isinstance(tab, int) else 0)
        old_folders = list(self.s["library_folders"])
        if dlg.exec() != SettingsDialog.Accepted:
            return
        self.s.save()
        self._apply_engine_settings(restart=True)
        self.rg_acts.get(self.s["rg_mode"], self.rg_acts["off"]).setChecked(True)
        self.apply_local_shortcuts()
        self.register_global_hotkeys()
        if self.s["library_folders"] != old_folders:
            self.libpanel.empty_hint.setVisible(not self.s["library_folders"])
            self.rescan_library()
        if self.playing_track is not None:
            QTimer.singleShot(300, lambda: self._show_now_playing(self.playing_track) if self.playing_track else None)

    # ---- 전역 단축키
    def register_global_hotkeys(self):
        mapping = {aid: global_shortcut(self.s, aid) for aid, *_ in ACTIONS}
        failed = self.ghk.register_all(self.winId(), mapping, self.s["media_keys"])
        self._ghk_hwnd = int(self.winId())
        if failed:
            self.statusBar().showMessage("전역 단축키 등록 실패: " + ", ".join(failed), 10000)

    def nativeEvent(self, event_type, message):
        aid = self.ghk.handle_native(event_type, message)
        if aid:
            f = self.handlers.get(aid)
            if f:
                QTimer.singleShot(0, f)
            return True, 0
        return super().nativeEvent(event_type, message)

    def showEvent(self, e):
        super().showEvent(e)
        if self._ghk_hwnd != int(self.winId()):
            QTimer.singleShot(0, self.register_global_hotkeys)

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange and self.isMinimized() and self.s["minimize_to_tray"] and self.tray:
            QTimer.singleShot(0, self.hide)
        super().changeEvent(e)

    def closeEvent(self, e):
        if not self._quitting and self.s["close_to_tray"] and self.tray:
            self.hide()
            e.ignore()
            if not self.s.get("tray_hint_shown"):
                self.tray.showMessage("soundwave", "트레이에서 계속 재생합니다. 종료는 트레이 아이콘 오른쪽 클릭 › 종료.",
                                      app_icon(), 4000)
                self._set_setting("tray_hint_shown", True)
            return
        self._shutdown()
        e.accept()
        QTimer.singleShot(0, QApplication.quit)

    def quit_app(self):
        self._quitting = True
        self.close()
        QApplication.quit()

    # ================= 탐색기에서 연 파일 / 기본 앱 =================
    def open_from_shell(self, paths):
        """탐색기에서 여러 파일을 한꺼번에 열면 파일마다 따로 들어오므로 잠깐 모았다가 한 번에 넣는다."""
        self._shell_paths.extend(paths)
        self._shell_timer.start()

    def _flush_shell_paths(self):
        paths, self._shell_paths = self._shell_paths, []
        seen, uniq = set(), []
        for p in paths:
            if p not in seen:
                seen.add(p)
                uniq.append(p)
        if uniq:
            self.load_paths(uniq, play=True)

    def set_as_default_app(self):
        if not winassoc.available():
            QMessageBox.information(self, "기본 앱", "설치판(soundwave.exe)에서만 설정할 수 있어.")
            return
        if not winassoc.register():
            QMessageBox.warning(self, "기본 앱", "파일 연결 정보를 등록하지 못했어.")
            return
        QMessageBox.information(
            self, "기본 음악 앱으로 설정",
            "윈도우는 프로그램이 스스로 기본 앱이 되는 걸 막아 둬서, 마지막 선택은 직접 해야 해.\n\n"
            "곧 열리는 설정 화면에서 맨 위 '기본값으로 설정'을 누르면 MP3·FLAC 등이 한 번에 soundwave로 바뀌어.\n"
            "(그 버튼이 없으면 형식별로 눌러서 soundwave를 고르면 돼)")
        winassoc.open_default_apps_settings()

    # ================= 자동 업데이트 =================
    def check_updates(self, silent=True):
        if self._checker is not None and self._checker.isRunning():
            return
        if self._pending_update is not None:
            if not silent:
                self._announce_ready(force_dialog=True)
            return
        self._checker = updater.UpdateChecker(download=True, parent=self)
        self._checker.result.connect(lambda kind, info: self._update_result(kind, info, silent))
        self._checker.start()

    def _update_result(self, kind, info, silent):
        if kind == "downloading":
            self.update_btn.setText(f"내려받는 중… ({info['version']})")
            self.statusBar().showMessage(f"soundwave {info['version']} 내려받는 중…", 5000)
        elif kind == "ready":
            self._pending_update = info
            self._announce_ready(force_dialog=not silent)
        elif kind == "none":
            self.update_btn.setText("업데이트 확인")
            self.update_btn.setToolTip(f"최신 버전 ({APP_VERSION})")
            if not silent:
                QMessageBox.information(self, "업데이트", f"최신 버전이야 ({APP_VERSION}).")
        elif kind == "available":
            self.update_btn.setText("업데이트 확인")
            if not silent:
                QMessageBox.information(self, "업데이트", f"새 버전 {info['version']}이 있어. 설치판(exe)에서 자동으로 받아져.")
        elif kind == "error":
            self.update_btn.setText("업데이트 확인")
            if not silent:
                QMessageBox.warning(self, "업데이트", info.get("message", "실패"))

    def _update_button(self):
        if self._pending_update is not None:
            self.apply_update_now()
        else:
            self.update_btn.setText("확인 중…")
            QTimer.singleShot(8000, lambda: self.update_btn.setText("업데이트 확인") if self._pending_update is None else None)
            self.check_updates(silent=False)

    def _announce_ready(self, force_dialog=False):
        info = self._pending_update
        v = info.get("version", "")
        self.update_btn.setText(f"⬆ 업데이트 ({v})")
        self.update_btn.setToolTip(f"soundwave {v} 준비됨 — 누르면 적용하고 다시 시작")
        w = self.tb.widgetForAction(self.update_btn)
        if w is not None:
            w.setStyleSheet("QToolButton { background: palette(highlight); color: palette(highlighted-text);"
                            " border-radius: 4px; padding: 2px 8px; font-weight: bold; }")
        self.apply_update_act.setText(f"업데이트 적용하고 다시 시작 ({v})")
        self.apply_update_act.setVisible(True)
        self.statusBar().showMessage(f"soundwave {v} 준비됨 — 종료하거나 다음에 켤 때 적용돼", 10000)
        if force_dialog:
            notes = (info.get("notes") or "").strip()
            r = QMessageBox.question(self, "업데이트 준비됨",
                                     f"soundwave {v} 준비됐어.\n\n{notes[:800]}\n\n지금 다시 시작해서 적용할까?")
            if r == QMessageBox.Yes:
                self.apply_update_now()
        elif self.tray:
            self.tray.showMessage("soundwave", f"{v} 업데이트 준비됨 — 다음에 켤 때 적용돼요", app_icon(), 4000)

    def apply_update_now(self):
        if self._pending_update is None:
            return
        self._restart_after_update = True
        self.quit_app()

    def _shutdown(self):
        self.save_playlists()
        self._save_state()
        self.ghk.unregister_all()
        if self._scanner is not None:
            self._scanner.abort()
            self._scanner.wait(3000)
        self.engine.stop()
        if self.tray:
            self.tray.hide()
        if self._pending_update is not None and (self.s.get("auto_update", True) or self._restart_after_update):
            updater.launch_installer(self._pending_update, restart=self._restart_after_update)
