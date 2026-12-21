"""Hintergrund-Dienst ``lmu-video-worker``: arbeitet die Video-Warteschlange (video.db) ab.

Pro Video: kleinste mp4-Spur laden (hoechstens ``video_max_downloads`` gleichzeitig, Wiederholung mit Backoff,
Fortsetzen per Range) -> ffmpeg zu 16 kHz Mono -> transkribieren (lokal faster-whisper oder OpenAI) -> Ergebnis in
video.db + Abschnitte in die Wissensbasis (scope 'video'). Robust gegen Neustarts: beim Start gehen laufende Auftraege
zurueck in die Warteschlange; Fehler werden bis zu dreimal mit wachsendem Abstand wiederholt.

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
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

from . import video as vd
from .config import Config, load_config

log = logging.getLogger("lmu_mail_mcp.video_worker")
OPENAI_KEY_PATH = "/etc/lmu-mail-mcp/openai.json"
OPENAI_PRICE_PER_MIN = {"whisper-1": 0.006, "gpt-4o-transcribe": 0.006, "gpt-4o-mini-transcribe": 0.003}


class Stopping(Exception):
    pass


# --------------------------------------------------------------------------- Laden + Umwandeln

def download(url: str, dest: Path, max_bytes: int = 4 << 30, attempts: int = 4, sleep=time.sleep) -> int:
    err: Exception | None = None
    for attempt in range(attempts):
        have = dest.stat().st_size if dest.exists() else 0
        headers = {"User-Agent": vd.USER_AGENT}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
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


def has_audio(path: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, timeout=120)
    return bool(r.stdout.strip())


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
        segs, _info = self._get().transcribe(audio, language="de", vad_filter=True, initial_prompt=prompt or None,
                                            hotwords=hotwords or None, beam_size=self.cfg.video_beam_size)
        out, last = [], 0.0
        for s in segs:
            txt = s.text.strip()
            if txt:
                out.append([round(s.start, 2), round(s.end, 2), txt])
            if time.time() - last > 10:
                progress(s.end / duration if duration else 0)
                last = time.time()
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

    # -- Vorbereitung (Download-Threads)
    def prepare(self, r) -> Path:
        oc = r["oc_id"]
        tracks = vd.pick_tracks(json.loads(r["tracks"] or "[]"))
        refreshed = False
        if not tracks:
            tracks, refreshed = self._refresh_tracks(oc), True
        if not tracks:
            raise vd.VideoError("Keine herunterladbare Videodatei (nicht oeffentlich oder nur Livestream).")
        mp4, wav = self.work / f"{oc}.mp4", self.work / f"{oc}.wav"
        tried = 0
        i = 0
        while i < len(tracks) and tried < 3:
            uri = tracks[i]
            i += 1
            tried += 1
            mp4.unlink(missing_ok=True)
            try:
                download(uri, mp4)
            except vd.VideoError as ex:
                if "HTTP 404" in str(ex) and not refreshed:     # Spur neu veroeffentlicht -> Adressen auffrischen
                    tracks, refreshed, i, tried = self._refresh_tracks(oc), True, 0, 0
                    continue
                raise
            if self.stop.is_set():
                raise Stopping()
            if not has_audio(mp4):
                log.info("%s: Spur ohne Ton, naechste", oc)
                continue
            to_wav(mp4, wav)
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
            except Stopping:
                self.db.x("UPDATE videos SET status='queued', phase=NULL WHERE oc_id=?", (oc,))
            except vd.VideoError as ex:
                final = "nicht abrufbar" in str(ex) or "Keine" in str(ex)
                st = self.db.fail(oc, str(ex), retry=not final)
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
                                    title=r["title"] or "", recorded=meta["recorded"])
        except Exception:  # noqa: BLE001 - Transkript ist gespeichert, Index holt der naechste Lauf nach
            log.exception("%s: Indexierung fehlgeschlagen", oc)
            n = 0
        wav.unlink(missing_ok=True)
        log.info("%s fertig: %.1f min Ton in %.1f min (RTF %.2f), %d Segmente, %d Index-Abschnitte, %.3f USD – %s",
                 oc, duration / 60, wall / 60, wall / duration if duration else 0, len(segs), n, cost,
                 (r["title"] or "")[:60])

    def run(self, once: bool = False) -> None:
        n = self.db.reset_running()
        for f in self.work.glob("*"):
            if f.suffix in (".mp4", ".wav"):
                f.unlink(missing_ok=True)
        log.info("Video-Worker gestartet (%s/%s, %d Threads, %d Downloads); %d Auftraege zurueckgesetzt",
                 self.backend.name, self.backend.model_name, self.cfg.video_threads, self.cfg.video_max_downloads, n)
        threads = [threading.Thread(target=self.download_loop, daemon=True, name=f"download-{i}")
                   for i in range(max(1, self.cfg.video_max_downloads))]
        for t in threads:
            t.start()
        try:
            while not self.stop.is_set():
                r = self.db.claim_ready()
                if not r:
                    if once and not self.db.queue_order():
                        break
                    self.backend.idle()
                    self.stop.wait(3)
                    continue
                try:
                    self.transcribe(r)
                except Stopping:
                    self.db.x("UPDATE videos SET status='queued', phase=NULL, progress=NULL, audio_path=NULL "
                              "WHERE oc_id=?", (r["oc_id"],))
                    break
                except vd.VideoError as ex:
                    log.warning("%s: %s", r["oc_id"], ex)
                    self.db.fail(r["oc_id"], str(ex))
                except Exception as ex:  # noqa: BLE001
                    log.exception("%s: Transkription fehlgeschlagen", r["oc_id"])
                    self.db.fail(r["oc_id"], f"Interner Fehler bei der Transkription ({type(ex).__name__}).")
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
    for t in db.q("SELECT t.oc_id, t.segments, v.title, v.series, v.created FROM transcripts t "
                  "JOIN videos v ON v.oc_id = t.oc_id"):
        links = db.links_for(t["oc_id"])
        link = links[0] if links else None
        vd.index_transcript(wissen, t["oc_id"], json.loads(t["segments"]),
                            course=(link["course_name"] if link else "") or (t["series"] or ""),
                            name=(link["name"] if link else "") or "", title=t["title"] or "",
                            recorded=vd.recorded_date(t["title"] or "", t["created"] or ""))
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
