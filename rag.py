# rag.py
import os
import json
import hashlib
import numpy as np
from typing import List, Dict, Tuple
from openai import OpenAI
from dotenv import load_dotenv
from db import db_conn, get_redis

load_dotenv()

# === OpenAI ===
_oai = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
EMBED_MODEL = os.getenv("EMBEDDINGS_MODEL", "text-embedding-3-small")

# === Tuning / Flag da .env ===
RAG_USE_CE = os.getenv("RAG_USE_CROSS_ENCODER", "false").lower() == "true"  # reranker LLM (disattivo per velocità)
RAG_CE_WEIGHT = float(os.getenv("RAG_CE_WEIGHT", "0.65"))

TITLE_BOOST = float(os.getenv("RAG_TITLE_BOOST", "1.2"))
TAGS_BOOST  = float(os.getenv("RAG_TAGS_BOOST",  "1.1"))

FINAL_TOP_K = int(os.getenv("RAG_TOP_K", "4"))              # meno contesto → più rapido e conciso
RAG_MULTI_QUERY_N = int(os.getenv("RAG_MULTI_QUERY_N", "1"))  # 0=off, 1=leggero, 2=più recall

# Stile di risposta
RAG_CONCISE = os.getenv("RAG_CONCISE", "true").lower() == "true"
RAG_MAX_WORDS = int(os.getenv("RAG_MAX_WORDS", "60"))
RAG_MAX_BULLETS = int(os.getenv("RAG_MAX_BULLETS", "3"))

# === Util ===
def _embed_texts(texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    resp = _oai.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in resp.data]

def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = (np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)

def _normalize_newlines(s: str) -> str:
    return (s or "").replace("\r\n", "\n").replace("\r", "\n")

# ---------- chunking/index ----------
def chunk_text(text: str, max_chars: int = 1100, overlap: int = 150) -> List[str]:
    import re
    text = _normalize_newlines(text).strip()
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks: List[str] = []
    buf = ""
    for p in paras:
        if len(buf) + len(p) + 1 <= max_chars:
            buf = (buf + "\n\n" + p) if buf else p
        else:
            if buf:
                chunks.append(buf)
            if overlap > 0 and chunks:
                tail = chunks[-1][-overlap:]
                buf = tail + "\n\n" + p
            else:
                buf = p
    if buf:
        chunks.append(buf)
    return chunks

def reindex_article(article_id: int) -> int:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, content FROM kb_articles WHERE id=%s", (article_id,))
            art = cur.fetchone()
            if not art:
                return 0
            # wipe vecchi chunk/embedding
            cur.execute("SELECT id FROM kb_chunks WHERE article_id=%s", (article_id,))
            old = [r["id"] for r in cur.fetchall()]
            if old:
                cur.execute("DELETE FROM kb_embeddings WHERE chunk_id IN (" + ",".join(["%s"]*len(old)) + ")", old)
                cur.execute("DELETE FROM kb_chunks WHERE article_id=%s", (article_id,))

            chunks = chunk_text(art["content"])
            if not chunks:
                return 0

            for i, ch in enumerate(chunks):
                cur.execute(
                    "INSERT INTO kb_chunks (article_id, chunk_index, content, updated_at) VALUES (%s,%s,%s,NOW())",
                    (article_id, i, ch)
                )
            cur.execute("SELECT id, chunk_index, content FROM kb_chunks WHERE article_id=%s ORDER BY chunk_index", (article_id,))
            rows = cur.fetchall()

            embeds = _embed_texts([r["content"] for r in rows])
            for r, emb in zip(rows, embeds):
                cur.execute(
                    "INSERT INTO kb_embeddings (chunk_id, embedding, updated_at) VALUES (%s, %s, NOW())",
                    (r["id"], json.dumps(emb))
                )
            return len(rows)

def reindex_all() -> Tuple[int, int]:
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM kb_articles ORDER BY id")
            ids = [r["id"] for r in cur.fetchall()]
    tot = 0
    for aid in ids:
        tot += reindex_article(aid)
    return (len(ids), tot)

# ---------- retrieval ----------
def fulltext_candidates(query: str, k: int = 12) -> List[Dict]:
    sql = """
      SELECT id, title, tags, content,
             MATCH(title,content) AGAINST (%s IN NATURAL LANGUAGE MODE) AS score
      FROM kb_articles
      WHERE MATCH(title,content) AGAINST (%s IN NATURAL LANGUAGE MODE)
      ORDER BY score DESC
      LIMIT %s
    """
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (query, query, k))
            articles = cur.fetchall()
            if not articles:
                return []
            ids = [a["id"] for a in articles]
            cur.execute(
                "SELECT c.id, c.article_id, a.title, a.tags, c.chunk_index, c.content "
                "FROM kb_chunks c JOIN kb_articles a ON a.id=c.article_id "
                f"WHERE c.article_id IN ({','.join(['%s']*len(ids))}) "
                "ORDER BY c.article_id, c.chunk_index",
                ids
            )
            return cur.fetchall()

def semantic_search(query: str, k: int = 8) -> List[Dict]:
    qemb = np.array(_embed_texts([query])[0], dtype=np.float32)
    BATCH = 800
    top: List[Tuple[float, Dict]] = []
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM kb_embeddings")
            total = cur.fetchone()["c"]
            offset = 0
            while offset < total:
                cur.execute(
                    "SELECT e.chunk_id, e.embedding, c.article_id, c.chunk_index, c.content, a.title, a.tags "
                    "FROM kb_embeddings e "
                    "JOIN kb_chunks c ON c.id=e.chunk_id "
                    "JOIN kb_articles a ON a.id=c.article_id "
                    "ORDER BY e.id LIMIT %s OFFSET %s",
                    (BATCH, offset)
                )
                rows = cur.fetchall()
                offset += BATCH
                for r in rows:
                    emb = np.array(json.loads(r["embedding"]), dtype=np.float32)
                    score = _cosine(qemb, emb)
                    item = {
                        "chunk_id": r["chunk_id"],
                        "article_id": r["article_id"],
                        "title": r["title"],
                        "tags": r.get("tags"),
                        "chunk_index": r["chunk_index"],
                        "content": r["content"],
                        "score": score
                    }
                    if len(top) < k:
                        top.append((score, item))
                        top.sort(key=lambda x: x[0])
                    else:
                        if score > top[0][0]:
                            top[0] = (score, item)
                            top.sort(key=lambda x: x[0])
    return [it for _, it in sorted(top, key=lambda x: x[0], reverse=True)]

def multi_query_reformulate(user_query: str, n: int) -> List[str]:
    """
    Genera n varianti sintetiche. Se n<=0, non fa chiamate extra.
    """
    if n <= 0:
        return []
    sys = {"role": "system", "content": (
        "Genera varianti sintetiche della query per coprire sinonimi. "
        "Massimo una riga per variante. Nessuna spiegazione."
    )}
    hum = {"role": "user", "content": user_query}
    r = _oai.chat.completions.create(
        model=MODEL,
        messages=[sys, hum],
        temperature=0.1,
        max_tokens=60
    )
    raw = (r.choices[0].message.content or "").strip()
    lines = [ln.strip(" -•\t") for ln in raw.splitlines() if ln.strip()]
    out = []
    for ln in lines:
        if ln[:2].isdigit() or (len(ln) > 1 and ln[0].isdigit() and ln[1] in {'.', ')'}):
            ln = ln.split(maxsplit=1)[1] if ' ' in ln else ln
        out.append(ln.strip())
        if len(out) >= n:
            break
    return out

def hybrid_retrieve(user_query: str, top_k: int | None = None) -> List[Dict]:
    if top_k is None:
        top_k = FINAL_TOP_K

    # FT + (eventuale) multi-query minimal
    variants = [user_query] + multi_query_reformulate(user_query, n=RAG_MULTI_QUERY_N)
    ft_chunks: List[Dict] = []
    seen = set()
    for q in variants:
        for row in fulltext_candidates(q, k=6):   # meno doc → più veloce
            key = (row["article_id"], row["chunk_index"])
            if key in seen:
                continue
            seen.add(key)
            ft_chunks.append(row)

    # Semantico ristretto
    sem_chunks = semantic_search(user_query, k=max(top_k, 6))

    # Merge + cosine + field boost
    all_chunks = ft_chunks + sem_chunks
    qemb = np.array(_embed_texts([user_query])[0], dtype=np.float32)
    scored: List[Tuple[float, Dict]] = []
    with db_conn() as conn:
        with conn.cursor() as cur:
            for ch in all_chunks:
                prior = float(ch.get("score", 0.0))
                emb = None
                if "score" not in ch:
                    cur.execute(
                        "SELECT e.embedding FROM kb_embeddings e WHERE e.chunk_id=("
                        "SELECT id FROM kb_chunks WHERE article_id=%s AND chunk_index=%s LIMIT 1)",
                        (ch["article_id"], ch["chunk_index"])
                    )
                    row = cur.fetchone()
                    if row:
                        emb = np.array(json.loads(row["embedding"]), dtype=np.float32)
                cosine = _cosine(qemb, emb) if emb is not None else prior
                # field boost (titolo/tags)
                boost = 1.0
                qtok = user_query.lower().split()
                ttl = (ch.get("title") or "").lower()
                tgs = (ch.get("tags") or "").lower()
                if ttl and any(tok in ttl for tok in qtok):
                    boost *= TITLE_BOOST
                if tgs and any(tok in tgs for tok in qtok):
                    boost *= TAGS_BOOST
                scored.append((cosine * boost, ch))

    prelim = [c for _, c in sorted(scored, key=lambda x: x[0], reverse=True)[:max(top_k*2, top_k+2)]]

    # Cross-encoder LLM (opzionale, disattivo per default)
    if not RAG_USE_CE:
        return prelim[:top_k]

    items = prelim[: min(len(prelim), 8)]
    prompt = "Valuta la rilevanza (0-100) di ogni estratto rispetto alla domanda.\n"
    prompt += f"Domanda: {user_query}\n\n"
    for i, c in enumerate(items, 1):
        snippet = _normalize_newlines(c["content"])[:600]
        prompt += f"[{i}] Titolo: {c['title']}\nTesto:\n{snippet}\n\n"
    prompt += "Rispondi SOLO con righe nel formato: i=numero, score=XX\n"

    r = _oai.chat.completions.create(
        model=MODEL,
        messages=[{"role":"system","content":"Sei un valutatore di pertinenza."},
                  {"role":"user","content":prompt}],
        temperature=0.0,
        max_tokens=150
    )
    raw = (r.choices[0].message.content or "").strip().lower()
    ce_scores = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            left, right = [p.strip() for p in line.split(",")]
            i = int(left.split("=")[1]); s = float(right.split("=")[1])
            if 1 <= i <= len(items):
                ce_scores[i-1] = max(0.0, min(100.0, s))
        except Exception:
            continue

    combined: List[Tuple[float, Dict]] = []
    for idx, c in enumerate(items):
        cos = next((sc for sc, ch in scored if ch is c), 0.0)
        ce  = (ce_scores.get(idx, 0.0) / 100.0)
        final = (1.0 - RAG_CE_WEIGHT) * cos + (RAG_CE_WEIGHT) * ce
        combined.append((final, c))
    return [c for _, c in sorted(combined, key=lambda x: x[0], reverse=True)[:top_k]]

# ---------- synthesis ----------
def _cache_key_for_answer(q: str) -> str:
    h = hashlib.sha256(q.encode("utf-8")).hexdigest()[:16]
    return f"rag:ans:{h}"

def synthesize_answer(user_query: str, chunks: List[Dict]) -> str:
    MAX_CTX = min(FINAL_TOP_K, len(chunks))
    selected = chunks[:MAX_CTX]
    ctx = "\n\n".join([
        f"[{i+1}] Titolo: {c['title']} (fonte: /admin/kb/{c['article_id']}/edit)\nContenuto:\n{_normalize_newlines(c['content'])}"
        for i, c in enumerate(selected)
    ])

    if RAG_CONCISE:
        sys = {
            "role": "system",
            "content": (
                "Rispondi in ITALIANO in modo ULTRA CONCISO:\n"
                f"- massimo {RAG_MAX_BULLETS} bullet (•), frasi corte\n"
                f"- massimo {RAG_MAX_WORDS} parole totali\n"
                "- niente preamboli/ripetizioni\n"
                "- cita [1],[2] solo se utile\n"
                "- chiudi con una riga d’invito all’azione breve (es. “Vuoi fissare una call?”)"
            )
        }
        max_tokens = 220
    else:
        sys = {
            "role": "system",
            "content": (
                "Rispondi in italiano in modo sintetico e chiaro. Integra da più fonti, deduplica; cita [1],[2] quando utile."
            )
        }
        max_tokens = 600

    usr = {
        "role": "user",
        "content": f"Domanda: {user_query}\n\nContenuti di riferimento:\n{ctx}\n\nRisposta:"
    }
    r = _oai.chat.completions.create(
        model=MODEL,
        messages=[sys, usr],
        temperature=0.2,
        max_tokens=max_tokens
    )
    return (r.choices[0].message.content or "").strip()

def rag_answer(user_query: str) -> str:
    # micro-cache 30s per velocizzare follow-up simili
    r = get_redis()
    k = _cache_key_for_answer(user_query.strip().lower())
    cached = r.get(k)
    if cached:
        return cached

    chunks = hybrid_retrieve(user_query, top_k=FINAL_TOP_K)
    if not chunks:
        ans = ("Non trovo info sufficienti nella KB per rispondere con precisione. "
               "Vuoi darmi un dettaglio in più?")
        r.setex(k, 30, ans)
        return ans

    ans = synthesize_answer(user_query, chunks)
    r.setex(k, 30, ans)
    return ans
