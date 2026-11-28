"""곡 정보(태그·기술 정보·리플레이게인·앨범아트) 읽기/쓰기."""
import base64
import dataclasses
import re
from dataclasses import dataclass
from pathlib import Path

import mutagen

EDIT_FIELDS = [
    ("title", "제목"),
    ("artist", "아티스트"),
    ("album", "앨범"),
    ("albumartist", "앨범 아티스트"),
    ("date", "연도"),
    ("tracknumber", "트랙 번호"),
    ("discnumber", "디스크 번호"),
    ("genre", "장르"),
]


@dataclass(eq=False)          # eq=False: 같은 곡이 두 번 들어가도 서로 다른 항목으로 취급
class Track:
    path: str
    title: str = ""
    artist: str = ""
    album: str = ""
    albumartist: str = ""
    date: str = ""
    tracknumber: str = ""
    discnumber: str = ""
    genre: str = ""
    duration: float = 0.0
    format: str = ""
    bitrate: int = 0
    samplerate: int = 0
    channels: int = 0
    bits: int = 0
    rg_track_gain: float | None = None
    rg_track_peak: float | None = None
    rg_album_gain: float | None = None
    rg_album_peak: float | None = None
    mtime: float = 0.0
    size: int = 0

    def to_dict(self):
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d):
        names = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def update_from(self, other: "Track"):
        for f in dataclasses.fields(self):
            setattr(self, f.name, getattr(other, f.name))

    @property
    def display_artist(self):
        return self.artist or self.albumartist or ""

    @property
    def album_artist(self):
        return self.albumartist or self.artist or ""


TRACK_FIELDS = [f.name for f in dataclasses.fields(Track)]

# 형식마다 태그 키 이름이 달라서 후보를 모두 소문자로 둔다.
KEYMAP = {
    "title": ["title", "tit2", "©nam", "wm/title"],
    "artist": ["artist", "tpe1", "©art", "author"],
    "album": ["album", "talb", "©alb", "wm/albumtitle"],
    "albumartist": ["albumartist", "album artist", "album_artist", "tpe2", "aart", "wm/albumartist"],
    "date": ["date", "year", "tdrc", "tyer", "©day", "wm/year"],
    "tracknumber": ["tracknumber", "track", "trck", "trkn", "wm/tracknumber"],
    "discnumber": ["discnumber", "disc", "tpos", "disk", "wm/partofset"],
    "genre": ["genre", "tcon", "©gen", "wm/genre"],
}

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _to_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        if not v:
            return ""
        first = v[0]
        if isinstance(first, tuple) and len(first) == 2:      # MP4 trkn/disk (3, 12)
            a, b = first
            return f"{a}/{b}" if b else str(a)
        return _to_str(first)
    if hasattr(v, "text") and not isinstance(v, str):       # ID3 frame / 타임스탬프
        txt = v.text
        return txt.strip() if isinstance(txt, str) else _to_str(list(txt))
    if hasattr(v, "value") and not isinstance(v, (str, bytes)):  # ASF attribute
        return _to_str(v.value)
    if isinstance(v, bytes):
        for enc in ("utf-8", "cp949", "latin-1"):
            try:
                return v.decode(enc).strip("\x00")
            except UnicodeDecodeError:
                continue
    return str(v).strip("\x00").strip()


def _parse_float(s: str):
    m = _NUM_RE.search(s or "")
    return float(m.group()) if m else None


def _format_name(m, p: Path) -> str:
    name = type(m).__name__.upper()
    table = {
        "MP3": "MP3", "EASYMP3": "MP3", "FLAC": "FLAC", "OGGVORBIS": "Vorbis",
        "OGGOPUS": "Opus", "OGGFLAC": "FLAC", "MP4": "AAC", "EASYMP4": "AAC",
        "WAVE": "WAV", "AIFF": "AIFF", "ASF": "WMA", "MONKEYSAUDIO": "APE",
        "WAVPACK": "WavPack", "MUSEPACK": "Musepack", "TRUEAUDIO": "TTA",
        "DSF": "DSD", "DSDIFF": "DSD",
    }
    fmt = table.get(name, p.suffix[1:].upper())
    if fmt == "AAC":
        codec = getattr(m.info, "codec", "") or ""
        if codec.startswith("alac"):
            fmt = "ALAC"
    return fmt


def _probe_with_av(t: Track):
    try:
        import av
        with av.open(t.path) as c:
            s = next(s for s in c.streams if s.type == "audio")
            cc = s.codec_context
            t.samplerate = cc.sample_rate or 0
            t.channels = cc.layout.nb_channels if cc.layout else 0
            if s.duration and s.time_base:
                t.duration = float(s.duration * s.time_base)
            elif c.duration:
                t.duration = c.duration / 1_000_000
            if not t.bitrate and c.bit_rate:
                t.bitrate = int(c.bit_rate / 1000)
    except Exception:
        pass


def read_track(path) -> Track:
    p = Path(path)
    t = Track(path=str(p), title=p.stem, format=p.suffix[1:].upper())
    try:
        st = p.stat()
        t.mtime, t.size = st.st_mtime, st.st_size
    except OSError:
        pass
    try:
        m = mutagen.File(str(p))
    except Exception:
        m = None
    if m is not None:
        info = m.info
        t.duration = float(getattr(info, "length", 0) or 0)
        br = getattr(info, "bitrate", 0) or 0
        t.bitrate = int(round(br / 1000)) if br >= 1000 else int(br)
        t.samplerate = int(getattr(info, "sample_rate", 0) or 0)
        t.channels = int(getattr(info, "channels", 0) or 0)
        t.bits = int(getattr(info, "bits_per_sample", 0) or 0)
        t.format = _format_name(m, p)
        tags = m.tags
        if tags is not None:
            try:
                keys = list(tags.keys())
            except Exception:
                keys = []
            lower = {}
            for k in keys:
                lower.setdefault(str(k).lower(), k)
            for fname, cands in KEYMAP.items():
                for c in cands:
                    k = lower.get(c)
                    if k is not None:
                        try:
                            val = _to_str(tags[k])
                        except Exception:
                            val = ""
                        if val:
                            setattr(t, fname, val)
                            break
            # 리플레이게인
            for lk, k in lower.items():
                if "replaygain" not in lk:
                    continue
                try:
                    val = _parse_float(_to_str(tags[k]))
                except Exception:
                    val = None
                if val is None:
                    continue
                if "track_gain" in lk:
                    t.rg_track_gain = val
                elif "track_peak" in lk:
                    t.rg_track_peak = val
                elif "album_gain" in lk:
                    t.rg_album_gain = val
                elif "album_peak" in lk:
                    t.rg_album_peak = val
        if not t.title:
            t.title = p.stem
    if not t.duration or not t.samplerate:
        _probe_with_av(t)
    if not t.bitrate and t.duration and t.size:
        t.bitrate = int(t.size * 8 / t.duration / 1000)
    return t


class TagError(Exception):
    pass


_ID3_FRAMES = {
    "title": "TIT2", "artist": "TPE1", "album": "TALB", "albumartist": "TPE2",
    "date": "TDRC", "tracknumber": "TRCK", "discnumber": "TPOS", "genre": "TCON",
}
_APE_KEYS = {
    "title": "Title", "artist": "Artist", "album": "Album", "albumartist": "Album Artist",
    "date": "Year", "tracknumber": "Track", "discnumber": "Disc", "genre": "Genre",
}
_ASF_KEYS = {
    "title": "Title", "artist": "Author", "album": "WM/AlbumTitle",
    "albumartist": "WM/AlbumArtist", "date": "WM/Year", "tracknumber": "WM/TrackNumber",
    "discnumber": "WM/PartOfSet", "genre": "WM/Genre",
}


def write_tags(path: str, values: dict):
    """values: {필드: 문자열}. 빈 문자열은 태그 삭제."""
    try:
        m = mutagen.File(path, easy=True)
    except Exception as e:
        raise TagError(f"파일을 열 수 없습니다: {e}")
    if m is None:
        raise TagError("태그 편집을 지원하지 않는 형식입니다")
    try:
        if m.tags is None:
            m.add_tags()
        tags = m.tags
        from mutagen.id3 import ID3, Frames
        from mutagen.apev2 import APEv2
        from mutagen.asf import ASFTags
        if isinstance(tags, ID3):                     # WAV/AIFF 등 일반 ID3
            for k, v in values.items():
                fid = _ID3_FRAMES[k]
                if v:
                    tags.setall(fid, [Frames[fid](encoding=3, text=[v])])
                else:
                    tags.delall(fid)
        elif isinstance(tags, APEv2):
            for k, v in values.items():
                key = _APE_KEYS[k]
                if v:
                    tags[key] = v
                elif key in tags:
                    del tags[key]
        elif isinstance(tags, ASFTags):
            for k, v in values.items():
                key = _ASF_KEYS[k]
                if v:
                    tags[key] = [v]
                elif key in tags:
                    del tags[key]
        else:                                         # EasyID3 / EasyMP4 / Vorbis comment
            for k, v in values.items():
                if v:
                    tags[k] = [v]
                else:
                    try:
                        if k in tags:
                            del tags[k]
                    except Exception:
                        pass
        m.save()
    except TagError:
        raise
    except PermissionError:
        raise TagError("파일에 쓸 권한이 없습니다 (다른 프로그램이 사용 중이거나 읽기 전용)")
    except Exception as e:
        raise TagError(str(e))


COVER_NAMES = ["cover", "folder", "front", "albumart", "album", "albumartsmall"]
COVER_EXTS = [".jpg", ".jpeg", ".png", ".webp", ".bmp"]


def get_cover(path: str) -> bytes | None:
    try:
        m = mutagen.File(path)
    except Exception:
        m = None
    if m is not None:
        try:
            pics = getattr(m, "pictures", None)
            if pics:
                front = [p for p in pics if p.type == 3]
                return (front or pics)[0].data
            tags = m.tags
            if tags is not None:
                if hasattr(tags, "getall"):
                    apics = tags.getall("APIC")
                    if apics:
                        front = [a for a in apics if a.type == 3]
                        return (front or apics)[0].data
                covr = tags.get("covr") if hasattr(tags, "get") else None
                if covr:
                    return bytes(covr[0])
                mbp = tags.get("metadata_block_picture") if hasattr(tags, "get") else None
                if mbp:
                    from mutagen.flac import Picture
                    return Picture(base64.b64decode(mbp[0])).data
                for k in ("Cover Art (Front)", "WM/Picture"):
                    try:
                        v = tags[k]
                    except Exception:
                        continue
                    raw = v.value if hasattr(v, "value") else (v[0].value if isinstance(v, list) else None)
                    if isinstance(raw, bytes):
                        idx = raw.find(b"\x00")
                        return raw[idx + 1:] if k.startswith("Cover") and idx >= 0 else raw
        except Exception:
            pass
    folder = Path(path).parent
    try:
        files = {f.name.lower(): f for f in folder.iterdir() if f.is_file()}
    except OSError:
        return None
    for n in COVER_NAMES:
        for e in COVER_EXTS:
            f = files.get(n + e)
            if f:
                try:
                    return f.read_bytes()
                except OSError:
                    return None
    for name, f in sorted(files.items()):
        if f.suffix.lower() in COVER_EXTS:
            try:
                return f.read_bytes()
            except OSError:
                return None
    return None


def parse_int(s) -> int:
    m = re.match(r"\s*(\d+)", str(s or ""))
    return int(m.group(1)) if m else 0


def fmt_time(sec) -> str:
    sec = int(max(0, sec or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
