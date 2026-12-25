"""Hintergrund-Dienst ``lmu-video-worker``: arbeitet die Video-Warteschlange (video.db) ab.

Pro Video: mp4-Spur laden (fuer Folien die Videospur um 1280 px, sonst die kleinste; hoechstens
``video_max_downloads`` gleichzeitig, Wiederholung mit Backoff, Fortsetzen per Range) -> ffmpeg zu 16 kHz Mono ->
transkribieren (lokal faster-whisper oder OpenAI) -> Folienwechsel erkennen (Standbild + Texterkennung) -> Ergebnis in
video.db + Abschnitte in die Wissensbasis (scope 'video'). Robust gegen Neustarts: beim Start gehen laufende Auftraege
zurueck in die Warteschlange; Fehler werden bis zu dreimal mit wachsendem Abstand wiederholt.

Daneben (eigener Thread): Moodle-Dateien aus dem Zwischenspeicher auswerten (medien.py: Office -> PDF, Bilder, Text in
Bildern). Angeforderte Dateien sofort, der Rest nur, wenn gerade nichts transkribiert wird.

Aufrufe:
  python -m lmu_mail_mcp.video_worker                 Dienst (systemd)
  python -m lmu_mail_mcp.video_worker --once          bis die Warteschlange leer ist, dann Ende
  python -m lmu_mail_mcp.video_worker --enqueue URL   Video einreihen (Test/Betrieb)
  python -m lmu_mail_mcp.video_worker --status        Stand der Warteschlange
"""

from __future__ import annotations

import argparse
import fcntl
import gc
import json
import logging
import math
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from . import medien as md
from . import video as vd
from .config import Config, load_config

log = logging.getLogger("lmu_mail_mcp.video_worker")
OPENAI_KEY_PATH = "/etc/lmu-mail-mcp/openai.json"
OPENAI_PRICE_PER_MIN = {"whisper-1": 0.006, "gpt-4o-transcribe": 0.006, "gpt-4o-mini-transcribe": 0.003}


class Stopping(Exception):
    pass


class NeedsLogin(Exception):
    """Video mit Anmeldung ist nicht (mehr) im Eingang - der Server laedt es beim naechsten Aufruf neu."""


# --------------------------------------------------------------------------- Laden + Umwandeln

def download(url: str, dest: Path, max_bytes: int = 4 << 30, attempts: int = 4, sleep=time.sleep,
             headers=None) -> int:
    """headers: Funktion fuer zusaetzliche Kopfzeilen (frisches Token je Versuch); gehen nicht an Weiterleitungsziele."""
    err: Exception | None = None
    for attempt in range(attempts):
        have = dest.stat().st_size if dest.exists() else 0
        req = urllib.request.Request(url, headers={"User-Agent": vd.USER_AGENT})
        if have:
            req.add_header("Range", f"bytes={have}-")
        for k, v in (headers() if headers else {}).items():
            req.add_unredirected_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:
                    have = 0
                total = have
                with open(dest, "ab" if have else "wb") as f:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        f.write(b)
                        total += len(b)
                        if total > max_bytes:
                            raise vd.VideoError("Videodatei groesser als erlaubt.")
                return total
        except urllib.error.HTTPError as ex:
            if ex.code == 416 and have:
                return have
            if ex.code in (401, 403, 404, 410):
                raise vd.VideoError(f"Videodatei nicht abrufbar (HTTP {ex.code}).")
            err = ex
        except (urllib.error.URLError, TimeoutError, ConnectionError) as ex:
            err = ex
        sleep(min(300, 10 * 3 ** attempt))
    raise vd.VideoError(f"Download fehlgeschlagen ({type(err).__name__ if err else 'unbekannt'}).")


def _has_stream(path: Path, kind: str) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=120)
    return bool(r.stdout.strip())


def has_audio(path: Path) -> bool:
    return _has_stream(path, "a")


def has_video(path: Path) -> bool:
    return _has_stream(path, "v")


def media_seconds(path: Path) -> float:
    """Dauer einer Video-/Tondatei; 0, wenn es keine ist"""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, timeout=120)
    try:
        return float(r.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return 0.0


def to_wav(src: Path, dst: Path) -> float:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                        "-c:a", "pcm_s16le", str(dst)], capture_output=True, text=True, timeout=3600)
    if r.returncode != 0 or not dst.exists():
        raise vd.VideoError("Ton konnte nicht umgewandelt werden (ffmpeg): " + (r.stderr or "")[-200:])
    return wav_seconds(dst)


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / float(w.getframerate())


def load_wav(path: Path):
    import numpy as np
    with wave.open(str(path)) as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise vd.VideoError("Unerwartetes Tonformat.")
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0


CHUNK_S = 900          # Ton stueckweise transkribieren: Merkmale brauchen ~47 MB je Minute (72 min -> > 3 GB)
CHUNK_SEARCH_S = 60    # Schnitt an der leisesten Stelle in den letzten 60 s vor der Grenze


def split_points(audio, sr: int = 16000, chunk_s: float = CHUNK_S, search_s: float = CHUNK_SEARCH_S) -> list[int]:
    """Schnittstellen (Samples) fuer Stuecke <= chunk_s, je an der leisesten 0,5-s-Stelle vor der Grenze
    (Sprechpause), damit kein Wort zerschnitten wird. -> [0, ..., len(audio)]"""
    import numpy as np
    n, step = len(audio), sr // 10                       # 100-ms-Raster
    cuts, start = [0], 0
    while n - start > chunk_s * sr:
        hi = start + int(chunk_s * sr)
        lo = max(start + sr, hi - int(search_s * sr))
        frames = audio[lo:hi][: (hi - lo) // step * step].reshape(-1, step)
        rms = np.sqrt((frames ** 2).mean(axis=1))
        win = np.convolve(rms, np.ones(5), "valid")          # 0,5 s gleitend
        start = lo + (int(win.argmin()) + 2) * step if len(win) else hi
        cuts.append(start)
    cuts.append(n)
    return cuts


# --------------------------------------------------------------------------- Transkription

class LocalBackend:
    """faster-whisper auf der CPU. Das Modell wird erst bei Bedarf geladen und nach 10 min Leerlauf freigegeben."""
    name = "local"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.model_name = cfg.video_model
        self._model = None
        self._last_used = 0.0

    def _get(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            t0 = time.time()
            kw = dict(device="cpu", compute_type=self.cfg.video_compute_type, cpu_threads=self.cfg.video_threads,
                      download_root=self.cfg.video_models_dir)
            try:                                   # vorhandenes Modell ohne Netz laden; nur beim ersten Mal laden
                self._model = WhisperModel(self.cfg.video_model, local_files_only=True, **kw)
            except Exception:  # noqa: BLE001
                self._model = WhisperModel(self.cfg.video_model, **kw)
            log.info("Modell %s geladen (%.0f s)", self.cfg.video_model, time.time() - t0)
        self._last_used = time.time()
        return self._model

    def idle(self) -> None:
        if self._model is not None and time.time() - self._last_used > 600:
            self._model = None
            gc.collect()
            log.info("Modell nach Leerlauf freigegeben")

    def transcribe(self, wav: Path, prompt: str, hotwords: str, duration: float, progress) -> tuple[list[list], float]:
        audio = load_wav(wav)
        cuts = split_points(audio)
        out, last = [], 0.0
        for a, b in zip(cuts, cuts[1:]):                 # Stuecke <= 15 min: Speicher bleibt begrenzt
            off = a / 16000
            segs, _info = self._get().transcribe(audio[a:b], language="de", vad_filter=True,
                                                initial_prompt=prompt or None, hotwords=hotwords or None,
                                                beam_size=self.cfg.video_beam_size)
            for s in segs:
                txt = s.text.strip()
                if txt:
                    out.append([round(off + s.start, 2), round(off + s.end, 2), txt])
                if time.time() - last > 10:
                    progress((off + s.end) / duration if duration else 0)
                    last = time.time()
            del segs
            gc.collect()
        self._last_used = time.time()
        return out, 0.0


class OpenAIBackend:
    """OpenAI-Transkription: Ton in Stuecke (< 25 MB) teilen, Zeitstempel zusammenfuehren. whisper-1 liefert
    Segmente; gpt-4o-*-transcribe nur Text je Stueck (dann kurze Stuecke = grobe Zeitstempel)."""
    name = "openai"

    def __init__(self, cfg: Config, key: str | None = None, post=None):
        self.cfg = cfg
        self.model_name = cfg.video_openai_model
        self.key = key or self._read_key()
        self._post = post or self._http_post
        self.chunk_s = 600 if self.model_name == "whisper-1" else 120

    @staticmethod
    def _read_key() -> str:
        try:
            k = json.loads(Path(OPENAI_KEY_PATH).read_text()).get("api_key", "")
        except (OSError, ValueError):
            k = ""
        if not k:
            raise vd.VideoError("OpenAI-Schluessel fehlt (/etc/lmu-mail-mcp/openai.json).")
        return k

    def idle(self) -> None:
        pass

    def _http_post(self, mp3: bytes, fields: dict) -> dict:
        import httpx
        for attempt in range(5):
            try:
                r = httpx.post("https://api.openai.com/v1/audio/transcriptions",
                               headers={"Authorization": f"Bearer {self.key}"}, data=fields,
                               files={"file": ("audio.mp3", mp3, "audio/mpeg")}, timeout=600)
            except httpx.HTTPError:
                time.sleep(10 * 2 ** attempt)
                continue
            if r.status_code == 200:
                return r.json()
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(10 * 2 ** attempt)
                continue
            raise vd.VideoError(f"OpenAI antwortet mit HTTP {r.status_code}.")
        raise vd.VideoError("OpenAI nicht erreichbar.")

    def _chunk(self, wav: Path, start: float, length: float) -> bytes:
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i",
                            str(wav), "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3", "-"],
                           capture_output=True, timeout=600)
        if r.returncode != 0:
            raise vd.VideoError("Tonstueck konnte nicht erzeugt werden.")
        return r.stdout

    def transcribe(self, wav: Path, prompt: str, hotwords: str, duration: float, progress) -> tuple[list[list], float]:
        out: list[list] = []
        n = max(1, math.ceil(duration / self.chunk_s))
        ptxt = (prompt + (" " + hotwords if hotwords and hotwords not in prompt else ""))[:800]
        for i in range(n):
            start = i * self.chunk_s
            length = min(self.chunk_s, duration - start)
            if length <= 0.5:
                break
            fields = {"model": self.model_name, "language": "de", "prompt": ptxt}
            if self.model_name == "whisper-1":
                fields.update({"response_format": "verbose_json", "timestamp_granularities[]": "segment"})
            else:
                fields["response_format"] = "json"
            data = self._post(self._chunk(wav, start, length), fields)
            if data.get("segments"):
                for s in data["segments"]:
                    txt = (s.get("text") or "").strip()
                    if txt:
                        out.append([round(start + float(s["start"]), 2), round(start + float(s["end"]), 2), txt])
            elif (data.get("text") or "").strip():
                out.append([round(start, 2), round(start + length, 2), data["text"].strip()])
            progress((i + 1) / n)
        cost = duration / 60 * OPENAI_PRICE_PER_MIN.get(self.model_name, 0.006)
        return out, round(cost, 4)


def make_backend(cfg: Config):
    if cfg.video_backend == "openai":
        return OpenAIBackend(cfg)
    return LocalBackend(cfg)


# --------------------------------------------------------------------------- Worker

class Worker:
    def __init__(self, cfg: Config, backend=None, wissen=None):
        self.cfg = cfg
        self.db = vd.VideoDB(cfg.video_db_path)
        self.work = Path(cfg.video_work_dir)
        self.work.mkdir(parents=True, exist_ok=True)
        self.backend = backend or make_backend(cfg)
        if wissen is None:
            from .wissen import WissenDB
            wissen = WissenDB(cfg.wissen_db_path)
        self.wissen = wissen
        self.stop = threading.Event()
        self.slides_dir = Path(cfg.video_slides_dir)
        self.dl_sem = threading.Semaphore(max(1, cfg.video_max_downloads))
        self.busy = threading.Event()          # gerade Transkription/Folien -> Datei-Auswertung wartet
        self.medien = md.MedienDB(cfg.media_db_path, cfg.media_cache_dir, cfg.media_images_dir) \
            if cfg.enable_media else None
        self._video_track: dict[str, str] = {}
        self._slides_lock = threading.Lock()
        self._slides_active: set[str] = set()

    # -- Vorbereitung (Download-Threads)
    def _local_files(self, v) -> list[Path]:
        """Mit Anmeldung vorab geladene Dateien (opencast.py)."""
        if v is None or v["access"] != "login":
            return []
        return [p for p in map(Path, json.loads(v["local"] or "[]")) if p.exists()]

    def _drop_local(self, oc: str) -> None:
        v = self.db.video(oc)
        if v is not None and v["local"]:
            for p in self._local_files(v):
                p.unlink(missing_ok=True)
            self.db.set_local(oc, None)

    def _prepare_local(self, r) -> Path:
        oc = r["oc_id"]
        files = self._local_files(r)
        if not files:
            self.db.set_local(oc, None)         # -> wird mit der naechsten Anmeldung neu geladen
            raise NeedsLogin()
        wav = self.work / f"{oc}.wav"
        src = next((p for p in files if has_audio(p)), None)
        if src is None:
            raise vd.VideoError("Keine Spur mit Ton gefunden.")
        to_wav(src, wav)
        return wav

    def prepare(self, r) -> Path:
        oc = r["oc_id"]
        if r["access"] == "login":
            return self._prepare_local(r)
        raw = json.loads(r["tracks"] or "[]")
        tracks = vd.pick_tracks(raw)
        slide_uri = vd.pick_slide_track(raw) if self.cfg.enable_slides else None
        if slide_uri:       # eine Datei fuer Ton und Folienbilder
            tracks = [slide_uri] + [t for t in tracks if t != slide_uri]
        refreshed = False
        if not tracks:
            tracks, refreshed = self._refresh_tracks(oc), True
        if not tracks:
            raise vd.VideoError("Keine herunterladbare Videodatei (nicht oeffentlich oder nur Livestream).")
        mp4, wav, video = self.work / f"{oc}.mp4", self.work / f"{oc}.wav", self.work / f"{oc}.video.mp4"
        tried = 0
        i = 0
        while i < len(tracks) and tried < 3:
            uri = tracks[i]
            i += 1
            tried += 1
            mp4.unlink(missing_ok=True)
            try:
                with self.dl_sem:
                    download(uri, mp4)
            except vd.VideoError as ex:
                if "HTTP 404" in str(ex) and not refreshed:     # Spur neu veroeffentlicht -> Adressen auffrischen
                    tracks, refreshed, i, tried = self._refresh_tracks(oc), True, 0, 0
                    continue
                raise
            if self.stop.is_set():
                raise Stopping()
            keep = uri == slide_uri and has_video(mp4)
            if not has_audio(mp4):
                log.info("%s: Spur ohne Ton, naechste", oc)
                if keep:
                    mp4.replace(video)
                    self._video_track[oc] = uri
                continue
            to_wav(mp4, wav)
            if keep:
                mp4.replace(video)          # fuer die Folien nach der Transkription
                self._video_track[oc] = uri
            mp4.unlink(missing_ok=True)
            return wav
        mp4.unlink(missing_ok=True)
        raise vd.VideoError("Keine Spur mit Ton gefunden.")

    def _refresh_tracks(self, oc: str) -> list[str]:
        ev = vd.fetch_event(("oc", oc))
        if ev["status"] in ("ok", "no_access"):
            ev.setdefault("oc_id", oc)
            self.db.save_event(ev)
        if ev["status"] != "ok":
            return []
        return vd.pick_tracks(ev["tracks"])

    def download_loop(self) -> None:
        while not self.stop.is_set():
            try:
                r = self.db.claim_download(self.cfg.video_max_downloads)
            except Exception:
                log.exception("Warteschlange nicht lesbar")
                self.stop.wait(30)
                continue
            if not r:
                self.stop.wait(5)
                continue
            oc = r["oc_id"]
            try:
                wav = self.prepare(r)
                self.db.set_phase(oc, "ready", audio_path=str(wav))
                log.info("%s bereit (%s)", oc, (r["title"] or "")[:70])
            except (Stopping, NeedsLogin):
                self.db.x("UPDATE videos SET status='queued', phase=NULL WHERE oc_id=?", (oc,))
            except vd.VideoError as ex:
                final = "nicht abrufbar" in str(ex) or "Keine" in str(ex)
                st = self.db.fail(oc, str(ex), retry=not final)
                if st == "failed":
                    self._drop_local(oc)
                log.warning("%s: %s -> %s", oc, ex, st)
            except Exception as ex:  # noqa: BLE001
                log.exception("%s: Vorbereitung fehlgeschlagen", oc)
                self.db.fail(oc, f"Interner Fehler bei der Vorbereitung ({type(ex).__name__}).")

    # -- Transkription (Haupt-Thread)
    def context(self, r) -> dict:
        links = self.db.links_for(r["oc_id"])
        link = links[0] if links else None
        course = (link["course_name"] if link else "") or (r["series"] or "")
        name = (link["name"] if link else "") or ""
        topic = (link["topic"] if link else "") or ""
        vocab = json.loads(link["vocab"] or "[]") if link else []
        terms = vd.vocab_terms(vd.vocab_texts(self.wissen, vocab), exclude=f"{course} {name} {r['title'] or ''}")
        prompt, hot = vd.build_prompts(course=course, topic=topic, name=name, title=r["title"] or "", terms=terms)
        return {"course": course, "name": name, "topic": topic, "vocab_sources": len(vocab), "terms": terms,
                "prompt": prompt, "hotwords": hot}

    def transcribe(self, r) -> None:
        oc = r["oc_id"]
        wav = Path(r["audio_path"] or "")
        if not wav.exists():
            self.db.fail(oc, "Tondatei fehlt (Neustart?) - wird neu geladen.")
            return
        ctx = self.context(r)
        duration = wav_seconds(wav)

        def progress(p: float) -> None:
            self.db.progress(oc, p)
            if self.stop.is_set():
                raise Stopping()
        t0 = time.time()
        segs, cost = self.backend.transcribe(wav, ctx["prompt"], ctx["hotwords"], duration, progress)
        wall = time.time() - t0
        creators = json.loads(r["creators"] or "[]") if r["creators"] else []
        meta = {"title": vd.clean_title(r["title"] or ""), "course": ctx["course"], "moodle_name": ctx["name"],
                "topic": ctx["topic"], "lecturer": ", ".join(creators) or vd.lecturer_guess(r["title"] or "", ctx["name"]),
                "recorded": vd.recorded_date(r["title"] or "", r["created"] or ""), "duration_s": round(duration, 1),
                "backend": self.backend.name, "model": self.backend.model_name, "vocab_sources": ctx["vocab_sources"],
                "terms": ctx["terms"][:40], "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.db.save_transcript(oc, segments=segs, backend=self.backend.name, model=self.backend.model_name,
                                duration_s=duration, wall_s=wall, cost_usd=cost, prompt=ctx["prompt"],
                                hotwords=ctx["hotwords"], meta=meta)
        try:
            n = vd.index_transcript(self.wissen, oc, segs, course=ctx["course"], name=ctx["name"],
                                    title=r["title"] or "", recorded=meta["recorded"], slides=self.db.slide_items(oc),
                                    scope=vd.scope_of(r))
        except Exception:  # noqa: BLE001 - Transkript ist gespeichert, Index holt der naechste Lauf nach
            log.exception("%s: Indexierung fehlgeschlagen", oc)
            n = 0
        wav.unlink(missing_ok=True)
        log.info("%s fertig: %.1f min Ton in %.1f min (RTF %.2f), %d Segmente, %d Index-Abschnitte, %.3f USD – %s",
                 oc, duration / 60, wall / 60, wall / duration if duration else 0, len(segs), n, cost,
                 (r["title"] or "")[:60])

    # -- Folien (Haupt-Thread, nach der Transkription bzw. nachgeholt)
    def do_slides(self, oc: str) -> None:
        with self._slides_lock:                 # Haupt- und Datei-Thread koennen dasselbe Video greifen
            if oc in self._slides_active:
                return
            self._slides_active.add(oc)
        try:
            self._do_slides(oc)
        finally:
            with self._slides_lock:
                self._slides_active.discard(oc)

    def _do_slides(self, oc: str) -> None:
        video = self.work / f"{oc}.video.mp4"
        uri = self._video_track.pop(oc, "")
        self.db.request_slides(oc)
        self.db.x("UPDATE slides SET status='running' WHERE oc_id=?", (oc,))
        try:
            v = self.db.video(oc)
            local = self._local_files(v)
            if v is not None and v["access"] == "login" and not video.exists():
                src = next((p for p in local if has_video(p)), None)
                if src is None:
                    self.db.set_local(oc, None)
                    if local:
                        self.db.save_slides(oc, [], wall_s=0, track="", note="keine Videospur")
                    else:                       # wartet auf die naechste Anmeldung (opencast.fetch_pending)
                        self.db.x("UPDATE slides SET status='queued', attempts=MAX(attempts-1, 0) WHERE oc_id=?", (oc,))
                    return
                uri = src.name
                try:
                    video.hardlink_to(src)
                except OSError:
                    shutil.copyfile(src, video)
            if not video.exists():
                uri = vd.pick_slide_track(json.loads((v["tracks"] if v else None) or "[]")) or ""
                if not uri:
                    self._refresh_tracks(oc)
                    v = self.db.video(oc)
                    uri = vd.pick_slide_track(json.loads((v["tracks"] if v else None) or "[]")) or ""
                if not uri:
                    self.db.save_slides(oc, [], wall_s=0, track="", note="keine Videospur")
                    return
                with self.dl_sem:
                    download(uri, video)
            if self.stop.is_set():
                raise Stopping()
            res = md.extract_slides(video, self.slides_dir / oc, stop=self.stop)
            self.db.save_slides(oc, res["slides"], wall_s=res["wall_s"], track=uri, note=res["note"])
            n = vd.index_video(self.wissen, self.db, oc)
            log.info("%s Folien: %d erkannt in %.0f s (%d Index-Abschnitte)%s", oc, len(res["slides"]), res["wall_s"],
                     n, f" - {res['note']}" if res["note"] else "")
        except (Stopping, InterruptedError):
            self.db.x("UPDATE slides SET status='queued' WHERE oc_id=?", (oc,))
            raise Stopping()
        except vd.VideoError as ex:
            st = self.db.fail_slides(oc, str(ex), final="nicht abrufbar" in str(ex))
            log.warning("%s Folien: %s -> %s", oc, ex, st)
        except Exception as ex:  # noqa: BLE001
            log.exception("%s: Folien fehlgeschlagen", oc)
            self.db.fail_slides(oc, f"Interner Fehler ({type(ex).__name__})")
        finally:
            video.unlink(missing_ok=True)
            s = self.db.slides(oc)
            if s and s["status"] in ("done", "failed"):
                self._drop_local(oc)

    # -- Moodle-Dateien (eigener Thread)
    def media_loop(self) -> None:
        if self.medien is None:
            return
        n = self.medien.reset_running()
        if n:
            log.info("%d Datei-Auswertung(en) zurueckgesetzt", n)
        last_clean = 0.0
        work = self.work / "medien"
        while not self.stop.is_set():
            # angeforderte Folien sofort (nicht erst nach der laufenden Transkription)
            try:
                srow = self.db.claim_slides(min_priority=10) if self.cfg.enable_slides else None
            except Exception:  # noqa: BLE001
                log.exception("Folien-Warteschlange nicht lesbar")
                srow = None
            if srow is not None:
                if not self._slides_job(srow):
                    return
                continue
            try:
                r = self.medien.one("SELECT url FROM files WHERE status='queued' AND priority>=10 LIMIT 1")
                if r is None and self.busy.is_set():       # Hintergrund-Bestand nur, wenn sonst nichts laeuft
                    self.stop.wait(15)
                    continue
                row = self.medien.claim()
                if row is None:
                    if time.time() - last_clean > 3600:
                        last_clean = time.time()
                        k = md.cleanup(self.medien, self.wissen)
                        if k:
                            log.info("Datei-Zwischenspeicher: %d veraltete Eintraege entfernt", k)
                    self.stop.wait(20)
                    continue
            except Exception:  # noqa: BLE001
                log.exception("Datei-Warteschlange nicht lesbar")
                self.stop.wait(60)
                continue
            t0 = time.time()
            try:
                res = md.process_file(self.medien, self.wissen, row, work, ocr_images=self.cfg.media_ocr_images)
                log.info("Datei %s: %d Seiten, %d Bilder (%d mit Text)%s in %.0f s", (row["filename"] or "")[:60],
                         res["pages"], res["images"], res["image_texts"], ", umgewandelt" if res["converted"] else "",
                         time.time() - t0)
            except Exception as ex:  # noqa: BLE001
                log.warning("Datei %s: %s", (row["filename"] or "")[:60], str(ex)[:200])
                self.medien.fail(row["url"], f"{type(ex).__name__}: {str(ex)[:200]}")

    def _transcribe_job(self, r) -> bool:
        """-> False, wenn der Dienst anhaelt."""
        try:
            self.transcribe(r)
        except Stopping:
            self.db.x("UPDATE videos SET status='queued', phase=NULL, progress=NULL, audio_path=NULL "
                      "WHERE oc_id=?", (r["oc_id"],))
            return False
        except vd.VideoError as ex:
            log.warning("%s: %s", r["oc_id"], ex)
            self.db.fail(r["oc_id"], str(ex))
            (self.work / f"{r['oc_id']}.video.mp4").unlink(missing_ok=True)
            self._drop_failed(r["oc_id"])
            return True
        except Exception as ex:  # noqa: BLE001
            log.exception("%s: Transkription fehlgeschlagen", r["oc_id"])
            self.db.fail(r["oc_id"], f"Interner Fehler bei der Transkription ({type(ex).__name__}).")
            (self.work / f"{r['oc_id']}.video.mp4").unlink(missing_ok=True)
            self._drop_failed(r["oc_id"])
            return True
        if self.cfg.enable_slides:
            try:
                self.do_slides(r["oc_id"])
            except Stopping:
                return False
        else:
            self._drop_local(r["oc_id"])
        return True

    def _clean_inbox(self, max_age_s: float = 86400) -> None:
        """Reste im Eingang (abgebrochene Downloads, nicht mehr gebrauchte Dateien) nach einem Tag entfernen."""
        used = {f for r in self.db.q("SELECT local FROM videos WHERE local IS NOT NULL") for f in json.loads(r["local"])}
        for f in Path(self.cfg.video_inbox_dir).glob("*.*"):
            if f.suffix in (".mp4", ".teil") and str(f) not in used and time.time() - f.stat().st_mtime > max_age_s:
                f.unlink(missing_ok=True)

    def _drop_failed(self, oc: str) -> None:
        v = self.db.video(oc)
        if v is not None and v["status"] == "failed":
            self._drop_local(oc)

    def _slides_job(self, row) -> bool:
        try:
            self.do_slides(row["oc_id"])
        except Stopping:
            return False
        return True

    def run(self, once: bool = False) -> None:
        n = self.db.reset_running()
        self.db.reset_slides()
        for f in self.work.glob("*"):
            if f.suffix in (".mp4", ".wav"):
                f.unlink(missing_ok=True)
        self._clean_inbox()
        log.info("Video-Worker gestartet (%s/%s, %d Threads, %d Downloads, Folien %s, Dateien %s); "
                 "%d Auftraege zurueckgesetzt", self.backend.name, self.backend.model_name, self.cfg.video_threads,
                 self.cfg.video_max_downloads, "an" if self.cfg.enable_slides else "aus",
                 "an" if self.medien is not None else "aus", n)
        threads = [threading.Thread(target=self.download_loop, daemon=True, name=f"download-{i}")
                   for i in range(max(1, self.cfg.video_max_downloads))]
        if self.medien is not None and not once:
            threads.append(threading.Thread(target=self.media_loop, daemon=True, name="medien"))
        for t in threads:
            t.start()
        try:
            while not self.stop.is_set():
                # angeforderte Folien vor der naechsten Transkription, nachzuholende erst bei leerer Warteschlange
                row = self.db.claim_slides(min_priority=10) if self.cfg.enable_slides else None
                if row is not None:
                    self.busy.set()
                    if not self._slides_job(row):
                        break
                    continue
                r = self.db.claim_ready()
                if r is not None:
                    self.busy.set()
                    if not self._transcribe_job(r):
                        break
                    continue
                if self.cfg.enable_slides and not self.db.queue_order():
                    row = self.db.claim_slides()
                    if row is not None:
                        self.busy.set()
                        if not self._slides_job(row):
                            break
                        continue
                self.busy.clear()
                if once and not self.db.queue_order():
                    break
                self.backend.idle()
                self.stop.wait(3)
        finally:
            self.stop.set()
            for t in threads:
                t.join(timeout=30)


def reindex_all(cfg: Config) -> int:
    """Alle fertigen Transkripte mit dem aktuellen Kurs-/Namensstand neu indexieren (z. B. nach Kurs-Erkennung)."""
    from .wissen import WissenDB
    db = vd.VideoDB(cfg.video_db_path)
    wissen = WissenDB(cfg.wissen_db_path)
    n = 0
    for t in db.q("SELECT oc_id FROM transcripts"):
        if vd.index_video(wissen, db, t["oc_id"]):
            n += 1
    return n


def _single_instance(work: Path):
    work.mkdir(parents=True, exist_ok=True)
    fh = open(work / ".worker.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("Video-Worker laeuft bereits.")
    return fh


def main() -> None:
    ap = argparse.ArgumentParser(description="Video-Transkripte (Warteschlange abarbeiten)")
    ap.add_argument("--once", action="store_true", help="bis die Warteschlange leer ist")
    ap.add_argument("--enqueue", metavar="URL", help="Video-Link einreihen (cast.itunes/opencast)")
    ap.add_argument("--priority", type=int, default=0)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--reindex", action="store_true", help="alle Transkripte neu in die Wissensbasis schreiben")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("faster_whisper", "httpx", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    cfg = load_config()
    if args.status or args.enqueue:
        svc = vd.VideoService(cfg.video_db_path, cfg.video_realtime_factor)
        if args.enqueue:
            oc = svc.oc_id_for(args.enqueue, force=True)
            if not oc:
                raise SystemExit("Nicht aufloesbar: " + str((svc.db.mapped(args.enqueue) or {"error": "?"})["error"]))
            svc.ensure_meta(oc)
            print(oc, svc.db.enqueue(oc, args.priority), json.dumps(svc.status_view(oc), ensure_ascii=False))
        if args.status:
            print(json.dumps({**svc.db.stats(), **svc.db.queue_summary(cfg.video_realtime_factor)}, ensure_ascii=False))
        return
    if args.reindex:
        print(reindex_all(cfg), "Transkripte neu indexiert")
        return
    if not cfg.enable_video:
        log.info("Video-Transkripte sind abgeschaltet (enable_video=false).")
        while True:
            time.sleep(3600)
    lock = _single_instance(Path(cfg.video_work_dir))
    w = Worker(cfg)
    signal.signal(signal.SIGTERM, lambda *_: w.stop.set())
    signal.signal(signal.SIGINT, lambda *_: w.stop.set())
    w.run(once=args.once)
    lock.close()


if __name__ == "__main__":
    main()
