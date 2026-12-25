"""Hybride Suche: Stichwortsuche (SQLite FTS5/BM25) + semantische Suche (lokaler Embedding-Dienst),
zusammengefuehrt per Reciprocal Rank Fusion. Faellt der Embedding-Dienst aus, bleibt die Stichwortsuche."""

from __future__ import annotations

import json
import re
import urllib.request

EMBED_URL = "http://127.0.0.1:8096/search"
RRF_K = 60


def vector_search(query: str, scopes: list[str], k: int = 20, timeout: float = 6.0) -> list[dict] | None:
    try:
        req = urllib.request.Request(EMBED_URL, data=json.dumps({"query": query, "scopes": scopes, "k": k}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())["hits"]
    except Exception:
        return None


def _excerpt(chunk: str, query: str, n: int = 260) -> str:
    body = chunk.split("\n", 1)[1] if "\n" in chunk else chunk     # erste Zeile = Titel
    words = [w for w in re.findall(r"\w{4,}", query.lower())]
    pos = min([i for i in (body.lower().find(w[:6]) for w in words) if i >= 0] or [0])
    s = max(0, pos - 80)
    return ("… " if s else "") + re.sub(r"\s+", " ", body[s:s + n]).strip() + " …"


def passage(chunk: str, query: str, n: int = 700) -> str:
    """Laengerer Ausschnitt fuer den Kasten 'Bester Abschnitt': beginnt an Satz-/Zeilenanfang, Fundstelle vorne."""
    body = chunk.split("\n", 1)[1] if "\n" in chunk else chunk
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n\s*\n+", "\n", body).strip()
    if body[:1].islower():           # Abschnitte ueberlappen und beginnen oft mitten im Satz/Wort
        cut = min([i for i in (body.find(". ", 0, 250), body.find("\n", 0, 250)) if i >= 0] or [-1])
        if cut >= 0:
            body = body[cut + 1:].lstrip(". ").lstrip()
    if len(body) <= n:
        return body
    words = [w for w in re.findall(r"\w{4,}", query.lower())]
    pos = min([i for i in (body.lower().find(w[:6]) for w in words) if i >= 0] or [0])
    s = max(0, pos - n // 4)
    if s > 0:
        # Satzende = ". " nicht nach Ziffer/Abkuerzung (z. B. "9. Dezember", "z. B.") oder Zeilenumbruch
        ends = [m.end() for m in re.finditer(r"(?<![0-9])(?<!\b[a-zA-Z])\. (?=[A-ZÄÖÜ„\"(-])|\n", body[:s])]
        back = ends[-1] if ends else -1
        if back >= 0 and s - back < 300:
            s = back
        else:
            sp = body.find(" ", s)
            s = sp + 1 if 0 <= sp - s < 40 else s
    e = min(len(body), s + n)
    if e < len(body):
        dot = max(body.rfind(". ", s + n // 2, e + 100), body.rfind("\n", s + n // 2, e + 100))
        e = dot + 1 if dot > 0 else e
    return ("… " if s else "") + body[s:e].strip() + (" …" if e < len(body) else "")


VEC_REL = 0.035   # reine Vektor-Treffer nur, wenn hoechstens so viel schlechter als der beste (sonst Rauschen)


def hybrid_search(db, query: str, scopes: list[str], *, limit: int = 8, source: str | None = None,
                  w_fts: float = 1.0, w_vec: float = 1.2, w_fts_or: float = 0.4,
                  passages: dict | None = None, vec_rel: float | None = None) -> list[dict]:
    """passages (optional): wird mit url -> (bester Vektor-Abschnitt, Aehnlichkeit) gefuellt."""
    vec_rel = VEC_REL if vec_rel is None else vec_rel
    k = max(20, limit)          # groesserer Kandidatenpool, wenn danach noch nach Aktualitaet sortiert wird
    fts = db.search(query, scopes, source=source, limit=k)
    vec = vector_search(query, scopes, k)
    if not vec:
        return fts[:limit]
    fts_urls = {h["url"] for h in fts}
    top = vec[0]["score"]
    score: dict[str, float] = {}
    rows: dict[str, dict] = {}
    for rank, h in enumerate(fts):
        w = w_fts if h.get("mode", "and") == "and" else w_fts_or   # Teiltreffer (ODER) zaehlen weniger
        score[h["url"]] = score.get(h["url"], 0) + w / (RRF_K + rank + 1)
        rows[h["url"]] = h
    ids = [v["doc_id"] for v in vec]
    by_id = db.rows_by_id(ids)
    for rank, v in enumerate(vec):
        row = by_id.get(v["doc_id"])
        # scope hier noch einmal pruefen: die Vektoren tragen den Bereich vom Zeitpunkt ihrer Berechnung
        if not row or row["scope"] not in scopes or (source and row["source"] != source):
            continue
        url = row["url"]
        if url not in fts_urls and v["score"] < top - vec_rel:
            continue
        if passages is not None and url not in passages:
            passages[url] = (v["chunk"], v["score"])
        score[url] = score.get(url, 0) + w_vec / (RRF_K + rank + 1)
        if url not in rows:
            rows[url] = {**row, "snip": _excerpt(v["chunk"], query)}
        rows[url]["semantic"] = v["score"]
    out = sorted(rows.values(), key=lambda r: -score[r["url"]])[:limit]
    for r in out:
        r["score"] = round(score[r["url"]], 5)
    return out

