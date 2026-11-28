"""오디오 엔진: PyAV(FFmpeg) 디코딩 → sounddevice(PortAudio) 출력.

- WASAPI 독점 모드 지원 (실패하면 공유 모드로 자동 전환)
- 끊김 없는 재생(gapless): 다음 곡을 미리 디코딩해 같은 출력 스트림에 이어 붙인다
  (샘플레이트/채널이 다르면 스트림을 다시 열어야 해서 아주 짧은 틈이 생김)
- 리플레이게인(트랙/앨범) + 클리핑 방지
"""
import queue
import threading

import numpy as np
import av

try:
    import sounddevice as sd
    _SD_ERROR = None
except Exception as e:  # PortAudio가 없을 때
    sd = None
    _SD_ERROR = e

QUEUE_CHUNKS = 48          # 디코딩해 둘 조각 수(약 1~4초)


class DecodeError(Exception):
    pass


class Decoder:
    def __init__(self, path: str):
        try:
            self.container = av.open(path)
        except Exception as e:
            raise DecodeError(str(e))
        streams = [s for s in self.container.streams if s.type == "audio"]
        if not streams:
            self.container.close()
            raise DecodeError("오디오 스트림이 없습니다")
        self.stream = streams[0]
        self.stream.thread_type = "AUTO"
        cc = self.stream.codec_context
        self.samplerate = int(cc.sample_rate or 44100)
        try:
            nch = cc.layout.nb_channels
        except Exception:
            nch = 2
        self.channels = 1 if nch == 1 else 2
        self.layout = "mono" if self.channels == 1 else "stereo"
        tb = self.stream.time_base
        self._t0 = float(self.stream.start_time * tb) if (self.stream.start_time and tb) else 0.0
        if self.stream.duration and tb:
            self.duration = float(self.stream.duration * tb)
        elif self.container.duration:
            self.duration = self.container.duration / 1_000_000
        else:
            self.duration = 0.0
        self._reset_iter()
        self._skip_until = None

    def _reset_iter(self):
        self._iter = self.container.decode(self.stream)
        self._resampler = av.AudioResampler(format="flt", layout=self.layout, rate=self.samplerate)
        self._done = False
        self._errors = 0

    def _frames_to_np(self, frames):
        arrs = []
        for f in frames:
            a = f.to_ndarray().reshape(-1, self.channels)
            if len(a):
                arrs.append(a.astype(np.float32, copy=False))
        if not arrs:
            return None
        return arrs[0] if len(arrs) == 1 else np.concatenate(arrs)

    def read(self):
        """다음 오디오 조각 (프레임 수, 채널) float32. 끝이면 None."""
        while not self._done:
            try:
                frame = next(self._iter)
                self._errors = 0
            except StopIteration:
                self._done = True
                try:
                    return self._frames_to_np(self._resampler.resample(None))
                except Exception:
                    return None
            except Exception:
                self._errors += 1
                if self._errors > 50:
                    self._done = True
                continue
            data = self._frames_to_np(self._resampler.resample(frame))
            if data is None:
                continue
            if self._skip_until is not None:
                ftime = frame.time
                if ftime is None:
                    self._skip_until = None
                else:
                    end = ftime + len(data) / self.samplerate
                    if end <= self._skip_until:
                        continue
                    off = int((self._skip_until - ftime) * self.samplerate)
                    if off > 0:
                        data = data[off:]
                    self._skip_until = None
                    if not len(data):
                        continue
            return data
        return None

    def seek(self, sec: float):
        sec = max(0.0, sec)
        tb = self.stream.time_base
        target = sec + self._t0
        ts = int(target / tb) if tb else int(target * av.time_base)
        try:
            self.container.seek(ts, stream=self.stream, backward=True, any_frame=False)
        except Exception:
            self.container.seek(0, stream=self.stream)
        self._reset_iter()
        self._skip_until = target

    def close(self):
        try:
            self.container.close()
        except Exception:
            pass


def list_output_devices():
    """[(라벨, 장치 번호, 호스트 API 이름)]"""
    if sd is None:
        return []
    out = []
    try:
        apis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0:
                api = apis[d["hostapi"]]["name"]
                out.append((f"{d['name']} [{api}]", i, api))
    except Exception:
        pass
    return out


class AudioEngine:
    def __init__(self):
        self.events = queue.SimpleQueue()   # UI가 주기적으로 꺼내 감
        self._lock = threading.RLock()
        self._next_lock = threading.Lock()
        self.volume = 1.0
        self.muted = False
        self.rg_mode = "off"
        self.rg_preamp = 0.0
        self.rg_clip = True
        self.device_label = ""
        self.exclusive = False
        self.state = "stopped"             # stopped / playing / paused
        self.current = None
        self.duration = 0.0
        self._next = None
        self._next_token = 0
        self._stream = None
        self._stream_key = None
        self._dtype = "float32"
        self._q = None
        self._stop_evt = None
        self._thread = None
        self._leftover = None
        self._lo_off = 0
        self._frames = 0
        self._base = 0.0
        self.samplerate = 0
        self.channels = 0
        self.output_info = ""

    # ---------- 공개 API ----------
    def set_next(self, track):
        with self._next_lock:
            self._next = track
            self._next_token += 1

    def position(self) -> float:
        if self.current is None or not self.samplerate:
            return 0.0
        return self._base + self._frames / self.samplerate

    def play(self, track, start: float = 0.0) -> bool:
        with self._lock:
            self._stop_decoder()
            try:
                dec = Decoder(track.path)
            except DecodeError as e:
                self.events.put(("error", track, str(e)))
                return False
            if start > 0:
                dec.seek(start)
            try:
                self._ensure_stream(dec.samplerate, dec.channels)
            except Exception as e:
                dec.close()
                self._close_stream()
                self.state = "stopped"
                self.current = None
                self.events.put(("error", track, f"출력 장치를 열 수 없습니다: {e}"))
                return False
            self.current = track
            self.duration = dec.duration or track.duration
            self._frames = 0
            self._base = start
            self.state = "playing"
            self._start_decoder(dec, track)
            self.events.put(("track", track))
            return True

    def pause(self):
        if self.state == "playing":
            self.state = "paused"

    def resume(self):
        if self.state == "paused":
            self.state = "playing"

    def stop(self):
        with self._lock:
            self._stop_decoder()
            self._close_stream()
            self.state = "stopped"
            self.current = None
            self.duration = 0.0

    def seek(self, sec: float):
        with self._lock:
            track = self.current
            if track is None:
                return
            if self.duration:
                sec = min(sec, max(0.0, self.duration - 0.05))
            sec = max(0.0, sec)
            self._stop_decoder()
            try:
                dec = Decoder(track.path)
            except DecodeError as e:
                self.events.put(("error", track, str(e)))
                return
            dec.seek(sec)
            self._frames = 0
            self._base = sec
            self._start_decoder(dec, track)

    def reconfigure(self):
        """출력 장치/독점 모드/리플레이게인 설정이 바뀌었을 때 현재 위치에서 다시 연다."""
        with self._lock:
            self._close_stream_only()
            if self.current is not None and self.state != "stopped":
                was_paused = self.state == "paused"
                pos = self.position()
                track = self.current
                if self.play(track, pos) and was_paused:
                    self.state = "paused"

    def rg_gain(self, track) -> float:
        if self.rg_mode == "off" or track is None:
            return 1.0
        if self.rg_mode == "album":
            gain, peak = track.rg_album_gain, track.rg_album_peak
            if gain is None:
                gain, peak = track.rg_track_gain, track.rg_track_peak
        else:
            gain, peak = track.rg_track_gain, track.rg_track_peak
            if gain is None:
                gain, peak = track.rg_album_gain, track.rg_album_peak
        if gain is None:
            return 1.0
        lin = 10 ** ((gain + self.rg_preamp) / 20)
        if self.rg_clip and peak:
            lin = min(lin, 1.0 / peak)
        return lin

    # ---------- 출력 스트림 ----------
    def _resolve_device(self):
        if sd is None:
            return None, None
        for label, idx, api in list_output_devices():
            if label == self.device_label:
                return idx, api
        try:
            idx = sd.default.device[1]
            if idx is None or idx < 0:
                return None, None
            d = sd.query_devices(idx)
            return idx, sd.query_hostapis()[d["hostapi"]]["name"]
        except Exception:
            return None, None

    def _ensure_stream(self, sr, ch):
        key = (sr, ch, self.device_label, self.exclusive)
        if self._stream is not None and self._stream_key == key:
            return
        self._close_stream_only()
        if sd is None:
            raise RuntimeError(f"PortAudio를 불러올 수 없습니다 ({_SD_ERROR})")
        idx, api = self._resolve_device()
        is_wasapi = bool(api and "WASAPI" in api)
        attempts = []
        if self.exclusive and is_wasapi:
            for dt in ("float32", "int32", "int16"):
                attempts.append((dt, sd.WasapiSettings(exclusive=True), "WASAPI 독점"))
        shared_extra = None
        if is_wasapi:
            try:
                shared_extra = sd.WasapiSettings(auto_convert=True)
            except TypeError:
                shared_extra = None
        attempts.append(("float32", shared_extra, f"{api or '기본'} 공유"))
        last = None
        for dt, extra, label in attempts:
            try:
                st = sd.OutputStream(samplerate=sr, channels=ch, dtype=dt, device=idx,
                                     callback=self._callback, extra_settings=extra,
                                     latency="high")
                st.start()
            except Exception as e:
                last = e
                continue
            self._stream = st
            self._stream_key = key
            self._dtype = dt
            self.samplerate, self.channels = sr, ch
            bits = {"float32": "32bit float", "int32": "32bit", "int16": "16bit"}[dt]
            self.output_info = f"{label} · {bits}"
            if self.exclusive and label != "WASAPI 독점":
                why = "WASAPI 장치를 선택해야 합니다" if not is_wasapi else "장치가 이 형식을 거부했습니다"
                self.events.put(("warning", f"독점 모드로 열지 못해 공유 모드로 재생합니다 ({why})"))
            return
        raise last if last else RuntimeError("출력 장치가 없습니다")

    def _close_stream_only(self):
        st = self._stream
        self._stream = None
        self._stream_key = None
        if st is not None:
            try:
                st.abort()
                st.close()
            except Exception:
                pass

    def _close_stream(self):
        self._close_stream_only()
        self.output_info = ""

    # ---------- 디코딩 스레드 ----------
    def _start_decoder(self, dec, track):
        q = queue.Queue(maxsize=QUEUE_CHUNKS)
        evt = threading.Event()
        self._leftover = None
        self._q = q
        self._stop_evt = evt
        t = threading.Thread(target=self._decode_loop, args=(dec, track, q, evt), daemon=True)
        self._thread = t
        t.start()

    def _stop_decoder(self):
        if self._stop_evt is not None:
            self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._thread = None
        self._stop_evt = None
        self._q = None
        self._leftover = None

    def _decode_loop(self, dec, track, q, evt):
        sr, ch = dec.samplerate, dec.channels
        gain = np.float32(self.rg_gain(track))
        used_token = None

        def put(item):
            while not evt.is_set():
                try:
                    q.put(item, timeout=0.1)
                    return True
                except queue.Full:
                    pass
            return False

        try:
            while not evt.is_set():
                try:
                    data = dec.read()
                except Exception as e:
                    self.events.put(("warning", f"디코딩 오류: {e}"))
                    data = None
                if data is not None:
                    if gain != 1.0:
                        data = data * gain
                    if not put(data):
                        break
                    continue
                # 곡 끝 → 다음 곡
                with self._next_lock:
                    nxt, token = self._next, self._next_token
                if nxt is None or token == used_token:
                    put(("eos", None))
                    break
                used_token = token
                try:
                    nd = Decoder(nxt.path)
                except DecodeError as e:
                    self.events.put(("error", nxt, str(e)))
                    put(("eos", ("skip", nxt)))
                    break
                if nd.samplerate == sr and nd.channels == ch:
                    dec.close()
                    dec, track = nd, nxt
                    gain = np.float32(self.rg_gain(track))
                    if not put(("start", track, nd.duration or track.duration)):
                        break
                else:
                    nd.close()
                    put(("eos", ("play", nxt)))
                    break
        finally:
            dec.close()

    # ---------- PortAudio 콜백 (실시간 스레드) ----------
    def _callback(self, outdata, frames, time_info, status):
        q = self._q
        if self.state != "playing" or q is None:
            outdata.fill(0)
            return
        ch = outdata.shape[1]
        buf = np.zeros((frames, ch), dtype=np.float32)
        filled = 0
        while filled < frames:
            lo = self._leftover
            if lo is None:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, tuple):
                    kind = item[0]
                    if kind == "start":
                        self.current = item[1]
                        self.duration = item[2]
                        self._frames = 0
                        self._base = 0.0
                        self.events.put(("track", item[1]))
                    elif kind == "eos":
                        if self._q is q:
                            self._q = None
                        self.events.put(("ended", item[1]))
                        break
                    continue
                if item.shape[1] != ch:
                    continue
                self._leftover = lo = item
                self._lo_off = 0
            off = self._lo_off
            n = min(frames - filled, len(lo) - off)
            buf[filled:filled + n] = lo[off:off + n]
            filled += n
            off += n
            self._frames += n
            if off >= len(lo):
                self._leftover = None
            else:
                self._lo_off = off
        v = 0.0 if self.muted else self.volume
        if v != 1.0:
            buf *= np.float32(v)
        np.clip(buf, -1.0, 1.0, out=buf)
        dt = self._dtype
        if dt == "float32":
            outdata[:] = buf
        elif dt == "int32":
            outdata[:] = (buf.astype(np.float64) * 2147483647.0).astype(np.int32)
        else:
            outdata[:] = (buf * 32767.0).astype(np.int16)
