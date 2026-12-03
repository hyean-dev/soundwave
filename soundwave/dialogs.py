"""태그 편집 · 환경설정 · 단축키 목록 창."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QHeaderView, QKeySequenceEdit, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .audio import list_output_devices
from .hotkeys import ACTIONS, FIXED_KEYS, global_shortcut, local_shortcut, seq_to_win
from .tags import EDIT_FIELDS, fmt_time

MULTI = "<여러 값>"


class TagEditorDialog(QDialog):
    """선택한 곡(여러 곡 가능)의 태그 편집. 바뀐 칸만 저장한다."""

    def __init__(self, tracks, parent=None):
        super().__init__(parent)
        self.tracks = tracks
        n = len(tracks)
        self.setWindowTitle(f"태그 편집 — {Path(tracks[0].path).name}" if n == 1 else f"태그 편집 — {n}곡")
        self.resize(560, 0)
        v = QVBoxLayout(self)
        form = QFormLayout()
        self.edits = {}
        self.orig = {}
        for key, label in EDIT_FIELDS:
            vals = {getattr(t, key) or "" for t in tracks}
            e = QLineEdit()
            if len(vals) == 1:
                val = vals.pop()
                e.setText(val)
                self.orig[key] = val
            else:
                e.setPlaceholderText(MULTI)
                self.orig[key] = None
            form.addRow(label, e)
            self.edits[key] = e
        v.addLayout(form)
        if n == 1:
            t = tracks[0]
            box = QGroupBox("파일 정보")
            f2 = QFormLayout(box)

            def row(k, val):
                lab = QLabel(str(val))
                lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
                lab.setWordWrap(True)
                f2.addRow(k, lab)

            row("경로", t.path)
            row("형식", t.format)
            row("길이", fmt_time(t.duration))
            tech = [f"{t.samplerate/1000:g} kHz" if t.samplerate else "",
                    f"{t.bits} bit" if t.bits else "",
                    f"{t.bitrate} kbps" if t.bitrate else "",
                    {1: "모노", 2: "스테레오"}.get(t.channels, f"{t.channels}ch" if t.channels else "")]
            row("음질", " · ".join(x for x in tech if x))

            def rg(g, p):
                if g is None:
                    return "없음"
                return f"{g:+.2f} dB" + (f" (피크 {p:.6f})" if p else "")

            row("리플레이게인(트랙)", rg(t.rg_track_gain, t.rg_track_peak))
            row("리플레이게인(앨범)", rg(t.rg_album_gain, t.rg_album_peak))
            v.addWidget(box)
        else:
            v.addWidget(QLabel("비워 둔 '<여러 값>' 칸은 바꾸지 않습니다. 내용을 지우면 그 태그가 삭제됩니다."))
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("저장")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def changes(self):
        out = {}
        for key, e in self.edits.items():
            txt = e.text().strip()
            if self.orig[key] is None:
                if txt:
                    out[key] = txt
            elif txt != self.orig[key]:
                out[key] = txt
        return out


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle("환경설정")
        self.resize(720, 560)
        v = QVBoxLayout(self)
        tabs = QTabWidget()
        v.addWidget(tabs)
        tabs.addTab(self._output_tab(), "출력")
        tabs.addTab(self._rg_tab(), "리플레이게인")
        tabs.addTab(self._library_tab(), "라이브러리")
        tabs.addTab(self._hotkey_tab(), "단축키")
        tabs.addTab(self._general_tab(), "일반")
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("확인")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    # --- 출력
    def _output_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.dev = QComboBox()
        self.dev.addItem("시스템 기본 장치", "")
        for label, idx, api in list_output_devices():
            self.dev.addItem(label, label)
        i = self.dev.findData(self.s["output_device"])
        self.dev.setCurrentIndex(max(0, i))
        f.addRow("출력 장치", self.dev)
        self.excl = QCheckBox("WASAPI 독점 모드 (다른 소리를 끊고 장치를 혼자 씀 · 원음 그대로 출력)")
        self.excl.setChecked(self.s["exclusive"])
        f.addRow("", self.excl)
        hint = QLabel("독점 모드는 이름 끝이 [Windows WASAPI]인 장치를 골라야 동작합니다.\n"
                      "장치가 곡의 형식을 지원하지 않으면 자동으로 공유 모드로 재생합니다.\n"
                      "끊김 없는 재생(gapless)은 항상 켜져 있습니다 (앞뒤 곡의 샘플레이트가 같을 때).")
        hint.setStyleSheet("color: gray;")
        f.addRow("", hint)
        return w

    # --- 리플레이게인
    def _rg_tab(self):
        w = QWidget()
        f = QFormLayout(w)
        self.rg = QComboBox()
        for k, n in [("off", "사용 안 함"), ("track", "트랙 기준"), ("album", "앨범 기준")]:
            self.rg.addItem(n, k)
        self.rg.setCurrentIndex(max(0, self.rg.findData(self.s["rg_mode"])))
        f.addRow("모드", self.rg)
        self.pre = QDoubleSpinBox()
        self.pre.setRange(-15, 15)
        self.pre.setSingleStep(0.5)
        self.pre.setSuffix(" dB")
        self.pre.setValue(float(self.s["rg_preamp"]))
        f.addRow("프리앰프", self.pre)
        self.clip = QCheckBox("피크 정보로 클리핑 방지")
        self.clip.setChecked(self.s["rg_clip_prevent"])
        f.addRow("", self.clip)
        hint = QLabel("파일에 리플레이게인 태그가 있어야 적용됩니다 (foobar2000에서 스캔한 값 그대로 사용).")
        hint.setStyleSheet("color: gray;")
        f.addRow("", hint)
        return w

    # --- 라이브러리
    def _library_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("음악 폴더"))
        self.folders = QListWidget()
        self.folders.addItems(self.s["library_folders"])
        v.addWidget(self.folders)
        h = QHBoxLayout()
        add = QPushButton("추가…")
        rem = QPushButton("삭제")
        add.clicked.connect(self._add_folder)
        rem.clicked.connect(lambda: [self.folders.takeItem(self.folders.row(i)) for i in self.folders.selectedItems()])
        h.addWidget(add)
        h.addWidget(rem)
        h.addStretch(1)
        v.addLayout(h)
        self.scan_start = QCheckBox("시작할 때 바뀐 파일 스캔")
        self.scan_start.setChecked(self.s["scan_on_start"])
        v.addWidget(self.scan_start)
        return w

    def _add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "음악 폴더 선택")
        if d and not self.folders.findItems(d, Qt.MatchExactly):
            self.folders.addItem(d)

    # --- 단축키
    def _hotkey_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("칸을 클릭하고 원하는 키를 누르세요. 지우려면 칸을 클릭한 뒤 Backspace.\n"
                           "전역 단축키는 soundwave 창이 뒤에 있거나 트레이에 있어도 동작합니다."))
        self.hk = QTableWidget(len(ACTIONS), 3)
        self.hk.setHorizontalHeaderLabels(["동작", "앱 안에서", "전역 (어디서나)"])
        self.hk.verticalHeader().hide()
        self.hk.setSelectionMode(QAbstractItemView.NoSelection)
        self.hk.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.hk.setColumnWidth(1, 170)
        self.hk.setColumnWidth(2, 190)
        self.local_edits, self.global_edits = {}, {}
        for r, (aid, name, dl, dg) in enumerate(ACTIONS):
            it = QTableWidgetItem(name)
            it.setFlags(Qt.ItemIsEnabled)
            self.hk.setItem(r, 0, it)
            le = _KeyEdit(local_shortcut(self.s, aid))
            ge = _KeyEdit(global_shortcut(self.s, aid))
            self.hk.setCellWidget(r, 1, le)
            self.hk.setCellWidget(r, 2, ge)
            self.local_edits[aid] = le
            self.global_edits[aid] = ge
        v.addWidget(self.hk, 1)
        h = QHBoxLayout()
        self.media = QCheckBox("키보드 미디어 키(⏯ ⏭ ⏮ ⏹) 사용")
        self.media.setChecked(self.s["media_keys"])
        h.addWidget(self.media)
        h.addStretch(1)
        reset = QPushButton("기본값으로")
        reset.clicked.connect(self._reset_keys)
        h.addWidget(reset)
        v.addLayout(h)
        return w

    def _reset_keys(self):
        for aid, name, dl, dg in ACTIONS:
            self.local_edits[aid].setKeySequence(QKeySequence(dl))
            self.global_edits[aid].setKeySequence(QKeySequence(dg))

    # --- 일반
    def _general_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.follow = QCheckBox("선택 커서가 재생 중인 곡을 따라감")
        self.follow.setChecked(self.s["follow_playback"])
        self.min_tray = QCheckBox("최소화하면 트레이로")
        self.min_tray.setChecked(self.s["minimize_to_tray"])
        self.close_tray = QCheckBox("창을 닫으면 트레이로 (종료는 트레이 메뉴 또는 파일 › 종료)")
        self.close_tray.setChecked(self.s["close_to_tray"])
        self.notify = QCheckBox("창이 숨겨져 있을 때 곡이 바뀌면 알림")
        self.notify.setChecked(self.s["notify_on_track"])
        self.autoupd = QCheckBox("자동 업데이트 (켤 때 새 버전을 받아 두고, 종료하거나 다음에 켤 때 적용)")
        self.autoupd.setChecked(self.s.get("auto_update", True))
        self.lyr_online = QCheckBox("가사가 파일에 없으면 온라인(LRCLIB, lrclib.net)에서 찾기")
        self.lyr_online.setChecked(self.s.get("lyrics_online", True))
        for c in (self.follow, self.min_tray, self.close_tray, self.notify, self.autoupd, self.lyr_online):
            v.addWidget(c)
        v.addStretch(1)
        return w

    def _ok(self):
        loc = {aid: e.text() for aid, e in self.local_edits.items()}
        glo = {aid: e.text() for aid, e in self.global_edits.items()}
        problems = []
        for title, d in (("앱 안에서", loc), ("전역", glo)):
            seen = {}
            for aid, k in d.items():
                if not k:
                    continue
                if k in seen:
                    problems.append(f"[{title}] {k} 가 두 동작에 겹칩니다")
                seen[k] = aid
        for aid, k in glo.items():
            if k and seq_to_win(k) is None:
                problems.append(f"[전역] {k} 는 전역 단축키로 쓸 수 없습니다")
            elif k and seq_to_win(k)[0] == 0:
                problems.append(f"[전역] {k} 는 조합키(Ctrl/Alt/Shift/Win) 없이 쓰면 다른 프로그램 입력을 막습니다")
        if problems:
            r = QMessageBox.warning(self, "단축키 확인", "\n".join(problems) + "\n\n그대로 저장할까요?",
                                    QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        s = self.s
        s["output_device"] = self.dev.currentData()
        s["exclusive"] = self.excl.isChecked()
        s["rg_mode"] = self.rg.currentData()
        s["rg_preamp"] = self.pre.value()
        s["rg_clip_prevent"] = self.clip.isChecked()
        s["library_folders"] = [self.folders.item(i).text() for i in range(self.folders.count())]
        s["scan_on_start"] = self.scan_start.isChecked()
        s["hotkeys_local"] = loc
        s["hotkeys_global"] = glo
        s["media_keys"] = self.media.isChecked()
        s["follow_playback"] = self.follow.isChecked()
        s["minimize_to_tray"] = self.min_tray.isChecked()
        s["close_to_tray"] = self.close_tray.isChecked()
        s["notify_on_track"] = self.notify.isChecked()
        s["auto_update"] = self.autoupd.isChecked()
        s["lyrics_online"] = self.lyr_online.isChecked()
        self.accept()


class _KeyEdit(QKeySequenceEdit):
    """한 개의 키 조합만 받는 입력칸. Backspace로 지운다."""

    def __init__(self, text):
        super().__init__(QKeySequence(text))
        try:
            self.setMaximumSequenceLength(1)
        except AttributeError:
            self.editingFinished.connect(self._trim)
        try:
            self.setClearButtonEnabled(True)
        except AttributeError:
            pass
        le = self.findChild(QLineEdit)
        if le is not None:
            le.setPlaceholderText("키를 누르세요")

    def _trim(self):
        s = self.keySequence()
        if s.count() > 1:
            self.setKeySequence(QKeySequence(s[0]))

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Backspace, Qt.Key_Delete) and e.modifiers() == Qt.NoModifier:
            self.clear()
            return
        super().keyPressEvent(e)

    def text(self):
        return self.keySequence().toString(QKeySequence.PortableText)


class ShortcutsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("단축키 목록")
        self.resize(620, 640)
        v = QVBoxLayout(self)
        rows = [(name, local_shortcut(settings, aid), global_shortcut(settings, aid)) for aid, name, _, _ in ACTIONS]
        rows += [(desc, key, "") for key, desc in FIXED_KEYS]
        t = QTableWidget(len(rows), 3)
        t.setHorizontalHeaderLabels(["동작", "앱 안에서", "전역"])
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        t.setColumnWidth(1, 160)
        t.setColumnWidth(2, 170)
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                t.setItem(r, c, QTableWidgetItem(QKeySequence(val).toString(QKeySequence.NativeText) if c and val and r < len(ACTIONS) else val))
        v.addWidget(t)
        v.addWidget(QLabel("단축키는 도구 › 환경설정 › 단축키에서 바꿀 수 있습니다."))
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("닫기")
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
