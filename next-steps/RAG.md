perfetto — qui trovi **tutto integrato** per il RAG 2.0 (ibrido FT+semantico, cross-encoder, fielded retrieval, citazioni cliccabili, reindex on-change), **tabelle nuove**, **seed di esempio**, **script/CLI** e **comandi docker-ready** per popolare.

> Nota: il RAG gira **dentro il container `chatbot`** (FastAPI). Nessun servizio extra nel `docker-compose.yml`.

---

# ✅ File da **AGGIUNGERE o SOSTITUIRE**

## 1) `requirements.txt`  *(aggiunta `numpy`)*

```txt
fastapi>=0.111
uvicorn[standard]>=0.30
python-dotenv>=1.0
pydantic>=2.8

google-api-python-client>=2.140
google-auth>=2.33
google-auth-oauthlib>=1.2

openai>=1.47
redis>=5.0
pymysql>=1.1

langchain>=0.2
langgraph>=0.2
tiktoken>=0.7

jinja2>=3.1
python-multipart>=0.0.9
numpy>=1.26
```

---

## 2) `.env`  *(nuove variabili RAG)*

```env
# ---- RAG tuning ----
RAG_USE_CROSS_ENCODER=true
RAG_CE_WEIGHT=0.65
RAG_TITLE_BOOST=1.25
RAG_TAGS_BOOST=1.15
RAG_TOP_K=8
```

---

## 3) DB – **nuove/migrate tabelle**

### `db/init/03_chunks_embeddings.sql`  *(NUOVO)*

```sql
CREATE TABLE IF NOT EXISTS kb_chunks (
  id INT PRIMARY KEY AUTO_INCREMENT,
  article_id INT NOT NULL,
  chunk_index INT NOT NULL,
  content MEDIUMTEXT NOT NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (article_id) REFERENCES kb_articles(id) ON DELETE CASCADE,
  UNIQUE KEY uq_article_chunk (article_id, chunk_index)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS kb_embeddings (
  id INT PRIMARY KEY AUTO_INCREMENT,
  chunk_id INT NOT NULL,
  embedding JSON NOT NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (chunk_id) REFERENCES kb_chunks(id) ON DELETE CASCADE,
  UNIQUE KEY uq_chunk (chunk_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

### `db/init/04_alter_articles_tags.sql`  *(NUOVO)*

```sql
ALTER TABLE kb_articles
  ADD COLUMN tags VARCHAR(255) NULL AFTER title;
```

### `db/init/05_seed_kb_antonio.sql`  *(NUOVO — dati di esempio ispirati ai contenuti del sito)*

> NB: testo **riassuntivo** e **generico** (non quote). Modificalo liberamente dall’admin.

```sql
INSERT INTO kb_articles (title, tags, content, updated_at) VALUES
('Chi è Antonio Trento', 'bio, consulente, ai, automazioni', 
 'Antonio Trento è un consulente IT che aiuta PMI e team a progettare soluzioni scalabili: containerizzazione (Docker), backend Python, integrazione sistemi (n8n), database MySQL, frontend moderni e agenti AI (LangChain/LangGraph). Lavora per portare efficienza con automazioni, orchestrazione di workflow e knowledge base intelligenti.', NOW()),
('Progetti principali', 'portfolio, progetti, case studies', 
 '- Meet/Booking Bot: assistente web con prenotazione Google Calendar e link Meet automatico.\n- KB + RAG: ricerca ibrida full-text/vettoriale con sintesi multi-documento.\n- Churn Rate Toolkit: calcolo e predizione abbandono clienti (ML) con pipeline dati.\n- Automazioni n8n: integrazione SaaS, ETL e notifiche operative.\n- DevOps: container, build ottimizzate e deploy snelli.', NOW()),
('Churn Rate: analisi e predizione', 'churn, machine learning, dati', 
 'Toolkit per misurare churn storico e stimare rischio di abbandono per segmenti. Include feature engineering di base, modelli ML classici e report con suggerimenti operativi (retention e upsell).', NOW()),
('AI + AR/VR: integrazione', 'ar/vr, ai, realta aumentata', 
 'L\'AI migliora esperienze AR/VR con comprensione del contesto, ricerca naturale e personalizzazione. Esempi: assistente virtuale in scena, ricerca semantica di contenuti 3D, guide contestuali. Stack: modelli linguistici per intent parsing, API grafiche e motori AR.', NOW()),
('Servizi offerti', 'servizi, consulenza, sviluppo', 
 'Consulenza e sviluppo end-to-end: analisi requisiti, design architettura, implementazione (Python/JS), orchestrazione con Docker, integrazione API, data modeling, RAG e agenti AI, messa in produzione, monitoraggio e knowledge transfer.', NOW());
```

---

## 4) `rag.py`  *(NUOVO — motore RAG 2.0 completo: chunking, retrieval ibrido, cross-encoder, field boost, citazioni cliccabili)*

> **Copia l’intero file** qui sotto:

```python
import os
import json
import numpy as np
from typing import List, Dict, Tuple
from openai import OpenAI
from dotenv import load_dotenv
from db import db_conn

load_dotenv()
_oai = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
EMBED_MODEL = os.getenv("EMBEDDINGS_MODEL", "text-embedding-3-small")

RAG_USE_CE = os.getenv("RAG_USE_CROSS_ENCODER", "true").lower() == "true"
RAG_CE_WEIGHT = float(os.getenv("RAG_CE_WEIGHT", "0.65"))
TITLE_BOOST = float(os.getenv("RAG_TITLE_BOOST", "1.25"))
TAGS_BOOST  = float(os.getenv("RAG_TAGS_BOOST", "1.15"))
FINAL_TOP_K = int(os.getenv("RAG_TOP_K", "8"))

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

def multi_query_reformulate(user_query: str, n: int = 3) -> List[str]:
    sys = {"role": "system", "content": (
        "Produci varianti utili della query utente per coprire sinonimi e aspetti correlati. "
        "Rispondi con una lista numerata breve (massimo 3 righe), senza spiegazioni."
    )}
    hum = {"role": "user", "content": user_query}
    r = _oai.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[sys, hum],
        temperature=0.2,
        max_tokens=120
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
    return out or [user_query]

def _field_boost(query: str, title: str | None, tags: str | None) -> float:
    q = (query or "").lower()
    boost = 1.0
    if title and any(tok in title.lower() for tok in q.split()):
        boost *= TITLE_BOOST
    if tags and any(tok in (tags or "").lower() for tok in q.split()):
        boost *= TAGS_BOOST
    return boost

def hybrid_retrieve(user_query: str, top_k: int | None = None) -> List[Dict]:
    if top_k is None:
        top_k = FINAL_TOP_K
    variants = [user_query] + multi_query_reformulate(user_query, n=2)

    ft_chunks: List[Dict] = []
    seen = set()
    for q in variants:
        for row in fulltext_candidates(q, k=10):
            key = (row["article_id"], row["chunk_index"])
            if key in seen:
                continue
            seen.add(key)
            ft_chunks.append(row)

    sem_chunks = semantic_search(user_query, k=top_k)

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
                cosine *= _field_boost(user_query, ch.get("title"), ch.get("tags"))
                scored.append((cosine, ch))

    prelim = [c for _, c in sorted(scored, key=lambda x: x[0], reverse=True)[:max(top_k*2, top_k+4)]]

    if not RAG_USE_CE:
        return prelim[:top_k]

    # Cross-encoder via LLM (score 0..100)
    items = prelim[: min(len(prelim), 12)]
    prompt = "Valuta la rilevanza (0-100) di ogni estratto rispetto alla domanda.\n"
    prompt += f"Domanda: {user_query}\n\n"
    for i, c in enumerate(items, 1):
        snippet = _normalize_newlines(c["content"])[:800]
        prompt += f"[{i}] Titolo: {c['title']}\nTesto:\n{snippet}\n\n"
    prompt += "Rispondi SOLO con righe nel formato: i=numero, score=XX\n"

    r = _oai.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[{"role":"system","content":"Sei un valutatore di pertinenza."},
                  {"role":"user","content":prompt}],
        temperature=0.0,
        max_tokens=200
    )
    raw = (r.choices[0].message.content or "").strip().lower()
    ce_scores = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line: continue
        try:
            left, right = [p.strip() for p in line.split(",")]
            i = int(left.split("=")[1])
            s = float(right.split("=")[1])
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
def synthesize_answer(user_query: str, chunks: List[Dict]) -> str:
    MAX_CTX = min(FINAL_TOP_K, len(chunks))
    selected = chunks[:MAX_CTX]
    ctx = "\n\n".join([
        f"[{i+1}] Titolo: {c['title']} (fonte: /admin/kb/{c['article_id']}/edit)\nContenuto:\n{_normalize_newlines(c['content'])}"
        for i, c in enumerate(selected)
    ])
    sys = {
        "role": "system",
        "content": (
            "Sei un assistente esperto che risponde in italiano in modo sintetico ma completo. "
            "Comprendi l'intento, integra informazioni da più fonti, deduplica, evidenzia punti chiave. "
            "Cita tra parentesi i riferimenti [1], [2]... SOLO quando utili. "
            "Se mancano dati, dillo e suggerisci come procedere."
        )
    }
    usr = {
        "role": "user",
        "content": f"Domanda: {user_query}\n\nContenuti di riferimento:\n{ctx}\n\nRisposta chiara e strutturata:"
    }
    r = _oai.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[sys, usr],
        temperature=0.3,
        max_tokens=650
    )
    return (r.choices[0].message.content or "").strip()

def rag_answer(user_query: str) -> str:
    chunks = hybrid_retrieve(user_query, top_k=FINAL_TOP_K)
    if not chunks:
        return ("Non ho trovato informazioni sufficienti nella base di conoscenza per rispondere con precisione. "
                "Puoi specificare meglio la domanda o fornire più dettagli?")
    return synthesize_answer(user_query, chunks)
```

---

## 5) `agents.py`  *(SOSTITUISCI la versione attuale con questa — usa `rag_answer`)*

```python
import os
from typing import Optional
from dotenv import load_dotenv
from openai import OpenAI
from langgraph.graph import StateGraph, END
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from db import load_state
from rag import rag_answer

load_dotenv()
_oai = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

from typing import TypedDict
class RouterState(TypedDict):
    user_id: str
    message: str
    intent: Optional[str]
    response: Optional[str]

def classify_intent(message: str) -> str:
    sys = SystemMessage(content="Classifica il messaggio come 'booking' o 'support'. Rispondi SOLO con una parola.")
    hum = HumanMessage(content=message)
    resp = _oai.chat.completions.create(model=MODEL,
                                        messages=[sys.to_dict(), hum.to_dict()],  # type: ignore
                                        temperature=0.0,
                                        max_tokens=5)
    label = (resp.choices[0].message.content or "").strip().lower()
    return "booking" if "book" in label or "prenot" in label or "appunt" in label else "support"

def router_node(state: RouterState) -> RouterState:
    state["intent"] = classify_intent(state["message"])
    return state

def support_node(state: RouterState) -> RouterState:
    hist = load_state(state["user_id"]) or {}
    last_msgs = hist.get("messages", [])[-4:]
    prior = "\n".join([f"{m['role']}: {m['content']}" for m in last_msgs if isinstance(m, dict) and m.get("content")])
    q = state["message"] if not prior else f"(Contesto precedente: {prior})\n\nDomanda attuale: {state['message']}"
    state["response"] = rag_answer(q)
    return state

graph = StateGraph(RouterState)
graph.add_node("router", router_node)
graph.add_node("support", support_node)
graph.set_entry_point("router")
graph.add_conditional_edges("router", lambda s: s["intent"], {
    "support": "support",
    "booking": END
})
graph.add_edge("support", END)
support_orchestrator = graph.compile()

def run_support_agent(user_id: str, message: str) -> Optional[str]:
    out = support_orchestrator.invoke({"user_id": user_id, "message": message,
                                       "intent": None, "response": None},
                                      config=RunnableConfig())
    if out.get("intent") == "support":
        return out.get("response")
    return None
```

---

## 6) `admin_kb.py`  *(MODIFICA: hook reindex on-change + endpoint reindex)*

> Sostituisci **solo** create/update e aggiungi i due endpoint in fondo:

```python
from rag import reindex_article, reindex_all  # in cima

@router.post("/create")
def kb_create(
    request: Request,
    title: str = Form(...),
    content: str = Form(...),
    tags: str = Form(""),
    _user: str = Depends(admin_required)
):
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO kb_articles (title, tags, content, updated_at) VALUES (%s, %s, %s, NOW())",
                (title.strip(), tags.strip() or None, content.strip())
            )
            cur.execute("SELECT LAST_INSERT_ID() AS id")
            new_id = cur.fetchone()["id"]
    reindex_article(new_id)
    return RedirectResponse(url="/admin/kb/?created=1", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/{article_id}/update")
def kb_update(
    request: Request,
    article_id: int,
    title: str = Form(...),
    content: str = Form(...),
    tags: str = Form(""),
    _user: str = Depends(admin_required)
):
    _ = _get_article_or_404(article_id)
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE kb_articles SET title=%s, tags=%s, content=%s, updated_at=NOW() WHERE id=%s",
                (title.strip(), tags.strip() or None, content.strip(), article_id)
            )
    reindex_article(article_id)
    return RedirectResponse(url="/admin/kb/?updated=1", status_code=status.HTTP_303_SEE_OTHER)

@router.post("/reindex_all")
def kb_reindex_all(_user: str = Depends(admin_required)):
    n_articles, n_chunks = reindex_all()
    return JSONResponse({"ok": True, "articles": n_articles, "chunks": n_chunks})

@router.post("/{article_id}/reindex")
def kb_reindex_one(article_id: int, _user: str = Depends(admin_required)):
    n_chunks = reindex_article(article_id)
    if n_chunks == 0:
        raise HTTPException(status_code=404, detail="Articolo non trovato o vuoto")
    return JSONResponse({"ok": True, "chunks": n_chunks})
```

---

## 7) `templates/admin_kb_edit.html`  *(aggiungi campo **tags**)*

```html
<form method="post" action="{% if mode == 'create' %}/admin/kb/create{% else %}/admin/kb/{{ article.id }}/update{% endif %}">
  <div class="form-group">
    <label for="title">Titolo</label>
    <input id="title" type="text" name="title" required value="{{ article.title }}">
  </div>

  <div class="form-group">
    <label for="tags">Tag (separati da virgola)</label>
    <input id="tags" type="text" name="tags" value="{{ article.tags or '' }}" placeholder="es. ai, ar/vr, churn, langchain">
  </div>

  <div class="form-group">
    <label for="content">Contenuto (markdown/testo)</label>
    <textarea id="content" name="content" rows="16" required>{{ article.content }}</textarea>
  </div>

  <div class="form-actions">
    <button type="submit" class="btn primary">Salva</button>
    <a class="btn" href="/admin/kb/">Annulla</a>
    {% if mode == 'edit' %}
    <form method="post" action="/admin/kb/{{ article.id }}/delete" style="display:inline" onsubmit="return confirm('Eliminare questo articolo?');">
      <button class="btn danger" type="submit">Elimina</button>
    </form>
    {% endif %}
  </div>
</form>
```

---

## 8) `templates/admin_kb_list.html`  *(già con pulsanti Reindex — se vuoi, aggiungi una colonna “Tag”)*

Facoltativo, per mostrare i tag nell’elenco (serve anche adeguare la query in admin_kb_list per selezionare `tags`):

```html
<th style="width:180px">Tag</th>
...
<td>{{ r.tags }}</td>
```

---

## 9) `scripts/reindex_kb.py`  *(NUOVO — CLI docker-ready)*

```python
#!/usr/bin/env python3
from rag import reindex_all

if __name__ == "__main__":
    n_art, n_chunks = reindex_all()
    print(f"Reindex completato: articoli={n_art}, chunks={n_chunks}")
```

---

# ▶️ Guida pratica: **configurare e popolare il RAG**

## A) Alza i servizi

```bash
docker compose up -d --build
```

## B) Applica migrazioni (se il DB esiste già)

# 03) crea tabelle chunks + embeddings
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/03_chunks_embeddings.sql

# 04) aggiungi colonna tags
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/04_alter_articles_tags.sql

# 05) seed KB
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/05_seed_kb_antonio.sql

# 06) seed KB
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/06_seed_kb_from_site.sql

docker compose exec chatbot python scripts/reindex_kb.py


```bash
# tabelle chunks + embeddings
docker compose exec -T mysql sh -lc "mysql -ukb_user -pkb_pass knowledge_base < docker-entrypoint-initdb.d/03_chunks_embeddings.sql"

# aggiungi colonna tags
docker compose exec -T mysql sh -lc "mysql -ukb_user -pkb_pass knowledge_base < docker-entrypoint-initdb.d/04_alter_articles_tags.sql"
```

## C) Popola la KB con dati di esempio (ispirati ad antoniotrento.net)

```bash
docker compose exec -T mysql sh -lc "mysql -ukb_user -pkb_pass knowledge_base <  docker-entrypoint-initdb.d/05_seed_kb_antonio.sql"
```

## D) Reindex (genera chunk + embeddings)

* **Automatico**: quando crei/modifichi articoli da **Admin** l’indicizzazione parte da sola.
* **Globale** (CLI):

```bash
docker compose exec chatbot python scripts/reindex_kb.py
```

* **Da Admin**: `/admin/kb/` → “Reindicizza tutto” o “Reindex” per singolo articolo.

## E) Tuning via `.env` (opzionale)

```env
RAG_USE_CROSS_ENCODER=true     # reranker LLM acceso/spento
RAG_CE_WEIGHT=0.65             # peso reranker vs cosine
RAG_TITLE_BOOST=1.25           # boost se match nel titolo
RAG_TAGS_BOOST=1.15            # boost se match nei tag
RAG_TOP_K=8                    # chunk passati alla sintesi
```

Poi:

```bash
docker compose restart chatbot
```

## F) Test rapido dalla chat

* “Chi è Antonio? su cosa ha lavorato?”
* “integri la AI con realtà aumentata?”
* “churn rate: come lo gestisce?”

Vedrai risposte **riassuntive**, **multi-fonte**, con **citazioni cliccabili** tipo `[1]` → `/admin/kb/{id}/edit`.

---

## 🧩 FAQ rapide

* **Serve cambiare `docker-compose`?** No: il RAG vive in `chatbot`.
* **Dove stanno i vettori?** In `kb_embeddings` (JSON), similitudine cosine lato app.
* **Posso usare FAISS/pgvector?** Sì, ma per ora questo setup è zero-dipendenze extra e docker-friendly.
* **Posso caricare tanti articoli?** Sì; il retrieval semantico scorre in batch (BATCH=800). Aumenta RAM/CPU se cresci molto.

Se vuoi, posso aggiungere anche un endpoint protetto `/api/rag/reindex` per orchestrare il reindex da pipeline CI/CD.
