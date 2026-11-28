"""음악 라이브러리: SQLite 저장 + 폴더 스캔 + 재생목록용 곡 불러오기."""
import os
import re
import sqlite3
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .config import AUDIO_EXTS
from .tags import TRACK_FIELDS, Track, read_track


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def expand_paths(paths):
    """파일/폴더 목록 → 오디오 파일 목록(폴더는 하위까지, 이름순)."""
    out = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            found = []
            for root, dirs, files in os.walk(p):
                dirs.sort(key=natural_key)
                for f in files:
                    if Path(f).suffix.lower() in AUDIO_EXTS:
                        found.append(os.path.join(root, f))
            found.sort(key=lambda x: natural_key(x))
            out.extend(found)
        elif p.suffix.lower() in AUDIO_EXTS and p.exists():
            out.append(str(p))
    return out


class LibraryDB:
    def __init__(self, path):
        self.path = str(path)
        cols = ", ".join(f'"{f}"' for f in TRACK_FIELDS if f != "path")
        with self._con() as con:
            con.execute(f'CREATE TABLE IF NOT EXISTS tracks ("path" TEXT PRIMARY KEY, {cols})')
            have = {r[1] for r in con.execute("PRAGMA table_info(tracks)")}
            for f in TRACK_FIELDS:
                if f not in have:
                    con.execute(f'ALTER TABLE tracks ADD COLUMN "{f}"')

    def _con(self):
        return sqlite3.connect(self.path, timeout=30)

    def load_all(self):
        with self._con() as con:
            con.row_factory = sqlite3.Row
            rows = con.execute("SELECT * FROM tracks").fetchall()
        return [Track.from_dict({k: r[k] for k in r.keys()}) for r in rows]

    def known(self):
        with self._con() as con:
            return {r[0]: (r[1], r[2]) for r in con.execute('SELECT path, mtime, size FROM tracks')}

    def upsert(self, tracks):
        if not tracks:
            return
        cols = ", ".join(f'"{f}"' for f in TRACK_FIELDS)
        qs = ", ".join("?" for _ in TRACK_FIELDS)
        with self._con() as con:
            con.executemany(f"INSERT OR REPLACE INTO tracks ({cols}) VALUES ({qs})",
                            [[getattr(t, f) for f in TRACK_FIELDS] for t in tracks])

    def delete(self, paths):
        if not paths:
            return
        with self._con() as con:
            con.executemany("DELETE FROM tracks WHERE path = ?", [(p,) for p in paths])


class LibraryScanner(QThread):
    progress = Signal(int, int)         # 처리한 수, 전체
    done = Signal(int, int)             # 갱신, 삭제

    def __init__(self, db_path, folders, parent=None):
        super().__init__(parent)
        self.db_path = db_path
        self.folders = [os.path.abspath(f) for f in folders]
        self._abort = False

    def abort(self):
        self._abort = True

    def run(self):
        db = LibraryDB(self.db_path)
        known = db.known()
        files = []
        for f in self.folders:
            if os.path.isdir(f):
                files.extend(expand_paths([f]))
        found = set(files)
        todo = []
        for p in files:
            try:
                st = os.stat(p)
            except OSError:
                continue
            k = known.get(p)
            if not k or k[0] != st.st_mtime or k[1] != st.st_size:
                todo.append(p)
        removed = [p for p in known if p not in found]
        db.delete(removed)
        total = len(todo)
        batch = []
        for i, p in enumerate(todo, 1):
            if self._abort:
                break
            try:
                batch.append(read_track(p))
            except Exception:
                pass
            if len(batch) >= 200:
                db.upsert(batch)
                batch = []
            if i % 25 == 0 or i == total:
                self.progress.emit(i, total)
        db.upsert(batch)
        self.done.emit(total, len(removed))


class TrackLoader(QThread):
    """재생목록에 넣을 파일들의 태그를 백그라운드에서 읽는다."""
    loaded = Signal(object, object)       # (tracks, 요청 정보)

    def __init__(self, paths, request, cache=None, parent=None):
        super().__init__(parent)
        self.paths = paths
        self.request = request
        self.cache = cache or {}

    def run(self):
        out = []
        for p in expand_paths(self.paths):
            t = self.cache.get(p)
            if t is not None:
                try:
                    st = os.stat(p)
                    if st.st_mtime == t.mtime and st.st_size == t.size:
                        out.append(Track.from_dict(t.to_dict()))
                        continue
                except OSError:
                    pass
            try:
                out.append(read_track(p))
            except Exception:
                pass
        self.loaded.emit(out, self.request)
