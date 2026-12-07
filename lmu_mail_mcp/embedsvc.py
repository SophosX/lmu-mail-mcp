"""Lokaler Embedding-Dienst fuer die Wissenssuche (semantische Suche, kein Datenabfluss an Dritte).

* Modell: intfloat/multilingual-e5-small (ONNX via FastEmbed, CPU), 384 Dimensionen, "query:"/"passage:"-Praefixe.
* Zerlegt Dokumente aus wissen.db in Abschnitte (Altfragen: 1 Abschnitt pro Frage), rechnet neue/geaenderte nach
  (Abgleich ueber docs.hash), loescht Abschnitte entfernter Dokumente.
* Haelt alle Vektoren (float16) im Speicher; Suche = Skalarprodukt, gefiltert nach erlaubten Scopes.
* HTTP nur auf 127.0.0.1:8096:  POST /search {"query", "scopes": [...], "k"}  ->  {"hits": [{doc_id, score, chunk}]}
                                 GET  /status
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

log = logging.getLogger("lmu_embed")
DB_PATH = os.environ.get("WISSEN_DB", "/var/lib/lmu-mail-mcp/wissen.db")
MODEL = "intfloat/multilingual-e5-small"
DIM = 384
CACHE = "/var/lib/lmu-mail-mcp/models"
PORT = int(os.environ.get("EMBED_PORT", "8096"))
CHUNK_CHARS, OVERLAP = 1400, 200
MAX_CHUNKS_PER_DOC = 80

SCHEMA = """
CREATE TABLE IF NOT EXISTS emb_chunks (id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL, scope TEXT NOT NULL,
    no INTEGER NOT NULL, text TEXT NOT NULL, vec BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS emb_chunks_doc ON emb_chunks(doc_id);
CREATE TABLE IF NOT EXISTS emb_state (doc_id INTEGER PRIMARY KEY, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS emb_meta (k TEXT PRIMARY KEY, v TEXT);
"""


def chunk_doc(title: str, text: str, kind: str) -> list[str]:
    title = (title or "").strip()
    text = (text or "").strip()
    if kind == "altfrage":
        q = re.split(r"\n\nKommentare", text)[0]          # Frage + Optionen + richtige Antwort
        return [f"{title}\n{q}"[:1500]]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > CHUNK_CHARS:                        # sehr lange Absaetze hart teilen
            head, p = p[:CHUNK_CHARS], p[CHUNK_CHARS - OVERLAP:]
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 2 > CHUNK_CHARS and cur:
            chunks.append(cur)
            cur = cur[-OVERLAP:] + "\n" + p
        else:
            cur = (cur + "\n\n" + p) if cur else p
    if cur:
        chunks.append(cur)
    chunks = chunks[:MAX_CHUNKS_PER_DOC] or [title]
    return [f"{title}\n{c}" for c in chunks]


class Index:
    def __init__(self):
        from fastembed import TextEmbedding
        from fastembed.common.model_description import ModelSource, PoolingType
        try:
            TextEmbedding.add_custom_model(model=MODEL, pooling=PoolingType.MEAN, normalization=True,
                                           sources=ModelSource(hf=MODEL), dim=DIM, model_file="onnx/model.onnx")
        except Exception:
            pass
        self.model = TextEmbedding(MODEL, cache_dir=CACHE, threads=int(os.environ.get("EMBED_THREADS", "3")))
        self.db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None, timeout=60)
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        meta = dict(self.db.execute("SELECT k, v FROM emb_meta").fetchall())
        if meta.get("model") != MODEL:
            self.db.execute("DELETE FROM emb_chunks")
            self.db.execute("DELETE FROM emb_state")
            self.db.execute("INSERT OR REPLACE INTO emb_meta VALUES ('model', ?)", (MODEL,))
        self._load()
        self.status = {"model": MODEL, "pending": None, "last_cycle": None}

    def _load(self) -> None:
        rows = self.db.execute("SELECT id, doc_id, scope, vec FROM emb_chunks").fetchall()
        with self.lock:
            self.ids = np.array([r[0] for r in rows], dtype=np.int64)
            self.doc_ids = np.array([r[1] for r in rows], dtype=np.int64)
            self.scopes = np.array([r[2] for r in rows], dtype=object)
            self.mat = (np.frombuffer(b"".join(r[3] for r in rows), dtype=np.float16).reshape(-1, DIM)
                        if rows else np.zeros((0, DIM), dtype=np.float16))
        log.info("Vektoren geladen: %d Abschnitte", len(rows))

    def embed(self, texts: list[str], prefix: str) -> np.ndarray:
        return np.array(list(self.model.embed([prefix + t for t in texts], batch_size=32)), dtype=np.float32)

    # ---- Nachrechnen
    def cycle(self, max_docs: int = 60) -> int:
        """Ein Block: normale Dokumente zu 60, kurze Altfragen zu 600; neue Vektoren werden angehaengt."""
        todo = self.db.execute(
            "SELECT d.id, d.scope, d.title, d.text, d.kind, d.hash FROM docs d LEFT JOIN emb_state s ON s.doc_id = d.id "
            "WHERE s.hash IS NULL OR s.hash != d.hash ORDER BY (d.scope LIKE 'altfragen:%'), d.id LIMIT ?",
            (max_docs * 10,)).fetchall()
        if todo and not todo[0][1].startswith("altfragen:"):
            todo = [t for t in todo if not t[1].startswith("altfragen:")][:max_docs]
        pending = self.db.execute("SELECT COUNT(*) FROM docs d LEFT JOIN emb_state s ON s.doc_id = d.id "
                                  "WHERE s.hash IS NULL OR s.hash != d.hash").fetchone()[0]
        self.status["pending"] = pending
        gone = self.db.execute("SELECT doc_id FROM emb_state WHERE doc_id NOT IN (SELECT id FROM docs)").fetchall()
        for (did,) in gone:
            self.db.execute("DELETE FROM emb_chunks WHERE doc_id=?", (did,))
            self.db.execute("DELETE FROM emb_state WHERE doc_id=?", (did,))
        if not todo:
            if gone:
                self._load()
            return 0
        pieces, owners = [], []
        for did, scope, title, text, kind, h in todo:
            for i, c in enumerate(chunk_doc(title, text, kind)):
                pieces.append(c)
                owners.append((did, scope, i, h))
        vecs = self.embed(pieces, "passage: ").astype(np.float16)
        with self.lock:
            self.db.execute("BEGIN")
            try:
                for did in {o[0] for o in owners}:
                    self.db.execute("DELETE FROM emb_chunks WHERE doc_id=?", (did,))
                for (did, scope, i, h), text, v in zip(owners, pieces, vecs):
                    self.db.execute("INSERT INTO emb_chunks (doc_id, scope, no, text, vec) VALUES (?,?,?,?,?)",
                                    (did, scope, i, text[:2000], v.tobytes()))
                for did, scope, _t, _x, _k, h in todo:
                    self.db.execute("INSERT OR REPLACE INTO emb_state VALUES (?,?)", (did, h))
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            # Im Speicher: alte Abschnitte der Dokumente entfernen, neue anhaengen (statt alles neu zu laden)
            changed = np.array(sorted({o[0] for o in owners}), dtype=np.int64)
            keep = ~np.isin(self.doc_ids, changed)
            new_ids = [r[0] for r in self.db.execute(
                "SELECT id FROM emb_chunks WHERE doc_id IN (%s) ORDER BY doc_id, no" % ",".join("?" * len(changed)),
                [int(x) for x in changed])]
            order = sorted(range(len(owners)), key=lambda i: (owners[i][0], owners[i][2]))
            self.ids = np.concatenate([self.ids[keep], np.array(new_ids, dtype=np.int64)])
            self.doc_ids = np.concatenate([self.doc_ids[keep], np.array([owners[i][0] for i in order], dtype=np.int64)])
            self.scopes = np.concatenate([self.scopes[keep], np.array([owners[i][1] for i in order], dtype=object)])
            self.mat = np.vstack([self.mat[keep], vecs[order]]) if len(vecs) else self.mat[keep]
        return len(todo)

    def loop(self) -> None:
        while True:
            try:
                n = self.cycle()
                self.status["last_cycle"] = time.time()
                if n:
                    log.info("%d Dokumente eingebettet, offen: %s", n, self.status["pending"])
                    continue
            except Exception:
                log.exception("Einbettungs-Durchlauf fehlgeschlagen")
            time.sleep(60)

    # ---- Suche
    def search(self, query: str, scopes: list[str], k: int) -> list[dict]:
        q = self.embed([query], "query: ")[0].astype(np.float32)
        with self.lock:
            if not len(self.ids):
                return []
            mask = np.isin(self.scopes, np.array(scopes, dtype=object))
            if not mask.any():
                return []
            idx = np.nonzero(mask)[0]
            scores = self.mat[idx].astype(np.float32) @ q
            order = idx[np.argsort(-scores)[: k * 6]]
            best: dict[int, tuple[float, int]] = {}
            for j in order:
                did = int(self.doc_ids[j])
                s = float(self.mat[j].astype(np.float32) @ q)
                if did not in best or s > best[did][0]:
                    best[did] = (s, int(self.ids[j]))
        top = sorted(best.items(), key=lambda kv: -kv[1][0])[:k]
        out = []
        for did, (s, cid) in top:
            r = self.db.execute("SELECT text FROM emb_chunks WHERE id=?", (cid,)).fetchone()
            out.append({"doc_id": did, "score": round(s, 4), "chunk": r[0] if r else ""})
        return out


INDEX: Index | None = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keine Zugriffs-Logs (Suchbegriffe nicht protokollieren)
        pass

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/status":
            with INDEX.lock:
                n = int(len(INDEX.ids))
            return self._send(200, {**INDEX.status, "chunks": n})
        self._send(404, {"error": "unbekannt"})

    def do_POST(self):
        if self.path != "/search":
            return self._send(404, {"error": "unbekannt"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0") or 0)) or b"{}")
            hits = INDEX.search(str(req["query"])[:500], list(req.get("scopes") or []), int(req.get("k", 20)))
            self._send(200, {"hits": hits})
        except Exception as ex:  # noqa: BLE001
            log.exception("Suche fehlgeschlagen")
            self._send(500, {"error": type(ex).__name__})


def main() -> None:
    global INDEX
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    INDEX = Index()
    threading.Thread(target=INDEX.loop, daemon=True, name="embed-loop").start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
