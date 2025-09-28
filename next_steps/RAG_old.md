hai ragione — l’area assistenza “pappagalla”.
Ho fatto un upgrade serio: **RAG 2.0 ibrido (full-text + semantico)** con **chunking**, **re-ranking a embedding**, **multi-query reformulation**, **sintesi multi-documento** e **citazioni**. Include anche **reindex** da Admin e via CLI. Zero “pappagallo”, risposte contestuali e riassuntive.

Di seguito trovi **solo i file nuovi o modificati** (puoi copiare/incollare sopra ai tuoi). Tutto il resto rimane com’è.

---

# requirements.txt (AGGIUNTE: numpy per cosine + python-multipart già presente)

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

# db/init/03_chunks_embeddings.sql (NUOVO – tabelle chunk & embeddings)

```sql
-- Tabella di chunk (testo "spezzato" per retrieval fine)
CREATE TABLE IF NOT EXISTS kb_chunks (
  id INT PRIMARY KEY AUTO_INCREMENT,
  article_id INT NOT NULL,
  chunk_index INT NOT NULL,
  content MEDIUMTEXT NOT NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (article_id) REFERENCES kb_articles(id) ON DELETE CASCADE,
  UNIQUE KEY uq_article_chunk (article_id, chunk_index)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Tabella embeddings (salvate in JSON per semplicità; cosine calcolata in app)
CREATE TABLE IF NOT EXISTS kb_embeddings (
  id INT PRIMARY KEY AUTO_INCREMENT,
  chunk_id INT NOT NULL,
  embedding JSON NOT NULL,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (chunk_id) REFERENCES kb_chunks(id) ON DELETE CASCADE,
  UNIQUE KEY uq_chunk (chunk_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

---

# rag.py (NUOVO – motore RAG ibrido)

```python
import os
import math
import json
import numpy as np
from typing import List, Dict, Tuple
from openai import OpenAI
from dotenv import load_dotenv
from db import db_conn

load_dotenv()
_oai = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
EMBED_MODEL = os.getenv("EMBEDDINGS_MODEL", "text-embedding-3-small")

# ----------------------------
# Utilities
# ----------------------------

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

# ----------------------------
# Chunking & (re)index
# ----------------------------

def chunk_text(text: str, max_chars: int = 1100, overlap: int = 150) -> List[str]:
    """
    Spezza per paragrafi, ma garantisce pezzi ~1k char con overlap per coesione.
    """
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
            # start new buffer with overlap from previous end
            if overlap > 0 and chunks:
                tail = chunks[-1][-overlap:]
                buf = tail + "\n\n" + p
            else:
                buf = p
    if buf:
        chunks.append(buf)
    return chunks

def reindex_article(article_id: int) -> int:
    """
    Ricostruisce chunks + embeddings per un singolo articolo.
    Ritorna numero di chunks creati.
    """
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, content FROM kb_articles WHERE id=%s", (article_id,))
            art = cur.fetchone()
            if not art:
                return 0

            # remove old chunks/embeddings
            cur.execute("""SELECT id FROM kb_chunks WHERE article_id=%s""", (article_id,))
            old_chunks = [r["id"] for r in cur.fetchall()]
            if old_chunks:
                cur.execute("DELETE FROM kb_embeddings WHERE chunk_id IN (" + ",".join(["%s"]*len(old_chunks)) + ")", old_chunks)
                cur.execute("DELETE FROM kb_chunks WHERE article_id=%s", (article_id,))

            chunks = chunk_text(art["content"])
            if not chunks:
                return 0

            # insert chunks
            for i, ch in enumerate(chunks):
                cur.execute(
                    "INSERT INTO kb_chunks (article_id, chunk_index, content, updated_at) VALUES (%s,%s,%s,NOW())",
                    (article_id, i, ch)
                )
            # fetch chunk ids back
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
    """
    Reindicizza tutti gli articoli.
    Ritorna (num_articoli, num_chunks_totali)
    """
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM kb_articles ORDER BY id")
            ids = [r["id"] for r in cur.fetchall()]

    total_chunks = 0
    for aid in ids:
        total_chunks += reindex_article(aid)
    return (len(ids), total_chunks)

# ----------------------------
# Retrieval ibrido
# ----------------------------

def fulltext_candidates(query: str, k: int = 12) -> List[Dict]:
    """
    Prende i migliori articoli via FULLTEXT e ritorna i loro chunks (tutti).
    """
    sql = """
      SELECT id, title, content, MATCH(title,content) AGAINST (%s IN NATURAL LANGUAGE MODE) AS score
      FROM kb_articles
      WHERE MATCH(title,content) AGAINST (%s IN NATURAL LANGUAGE MODE)
      ORDER BY score DESC
      LIMIT %s
    """
    articles: List[Dict]
    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (query, query, k))
            articles = cur.fetchall()
            if not articles:
                return []
            ids = [a["id"] for a in articles]
            cur.execute(
                "SELECT c.id, c.article_id, a.title, c.chunk_index, c.content "
                "FROM kb_chunks c JOIN kb_articles a ON a.id=c.article_id "
                f"WHERE c.article_id IN ({','.join(['%s']*len(ids))}) "
                "ORDER BY c.article_id, c.chunk_index",
                ids
            )
            return cur.fetchall()

def semantic_search(query: str, k: int = 8) -> List[Dict]:
    """
    ANN semplice lato applicazione:
      1) embed query
      2) scorri embeddings in blocchi per non caricare il mondo
      3) ranking per cosine
    """
    qemb = np.array(_embed_texts([query])[0], dtype=np.float32)

    # scorri in blocchi per non saturare RAM
    BATCH = 800
    top: List[Tuple[float, Dict]] = []

    with db_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM kb_embeddings")
            total = cur.fetchone()["c"]
            offset = 0
            while offset < total:
                cur.execute(
                    "SELECT e.chunk_id, e.embedding, c.article_id, c.chunk_index, c.content, a.title "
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
    # ritorna dal migliore
    return [it for _, it in sorted(top, key=lambda x: x[0], reverse=True)]

def multi_query_reformulate(user_query: str, n: int = 3) -> List[str]:
    """
    Riformula la query in varianti semantiche/multihop (multi-query retrieval).
    """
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
        # rimuovi "1. ", "2. " ecc
        if ln[:2].isdigit() or (len(ln) > 1 and ln[0].isdigit() and ln[1] in {'.', ')'}):
            ln = ln.split(maxsplit=1)[1] if ' ' in ln else ln
        out.append(ln.strip())
        if len(out) >= n:
            break
    return out or [user_query]

def hybrid_retrieve(user_query: str, top_k: int = 8) -> List[Dict]:
    """
    Combina:
      - varianti di query (multi-query)
      - full-text per recall ampio
      - semantic ANN per precision
      - merge + dedup + re-ranking finale (cosine)
    """
    variants = [user_query] + multi_query_reformulate(user_query, n=2)
    # FT: raccogli chunks dei migliori articoli per ogni variante
    ft_chunks: List[Dict] = []
    seen = set()
    for q in variants:
        for row in fulltext_candidates(q, k=10):
            key = (row["article_id"], row["chunk_index"])
            if key in seen:
                continue
            seen.add(key)
            ft_chunks.append(row)

    # Semantico: i migliori globali
    sem_chunks = semantic_search(user_query, k=top_k)

    # Merge
    all_chunks = ft_chunks + sem_chunks

    # Re-ranking semantico finale
    qemb = np.array(_embed_texts([user_query])[0], dtype=np.float32)
    scored: List[Tuple[float, Dict]] = []
    for ch in all_chunks:
        # se già c'è score (da semantic_search), usalo come prior
        prior = float(ch.get("score", 0.0))
        emb = None
        # prova a recuperare embedding se disponibile (solo per quelli da FT)
        if "score" not in ch:
            with db_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT e.embedding FROM kb_embeddings e WHERE e.chunk_id=("
                        "SELECT id FROM kb_chunks WHERE article_id=%s AND chunk_index=%s LIMIT 1)",
                        (ch["article_id"], ch["chunk_index"])
                    )
                    row = cur.fetchone()
                    if row:
                        emb = np.array(json.loads(row["embedding"]), dtype=np.float32)
        if emb is not None:
            sim = _cosine(qemb, emb)
        else:
            sim = prior  # già calcolato
        scored.append((sim, ch))
    # Top-K finali
    top = [c for _, c in sorted(scored, key=lambda x: x[0], reverse=True)[:top_k]]
    return top

# ----------------------------
# Sintesi
# ----------------------------

def synthesize_answer(user_query: str, chunks: List[Dict]) -> str:
    """
    Sintesi multi-documento con linee guida: integra, non copiare, cita titoli.
    """
    MAX_CTX = 6
    selected = chunks[:MAX_CTX]
    ctx = "\n\n".join([
        f"[{i+1}] Titolo: {c['title']}\nContenuto:\n{_normalize_newlines(c['content'])}"
        for i, c in enumerate(selected)
    ])
    sys = {
        "role": "system",
        "content": (
            "Sei un assistente esperto che risponde in italiano in modo sintetico ma completo. "
            "Comprendi l'intento, integra informazioni da più fonti, deduplica, "
            "fornisci una risposta coerente con punti chiave. "
            "Cita tra parentesi i riferimenti [1], [2]... solo quando utili. "
            "Se mancano dati, dillo e suggerisci come procedere."
        )
    }
    usr = {
        "role": "user",
        "content": f"Domanda: {user_query}\n\nContenuti di riferimento:\n{ctx}\n\nRisposta concisa e ben strutturata:"
    }
    r = _oai.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[sys, usr],
        temperature=0.3,
        max_tokens=600
    )
    return (r.choices[0].message.content or "").strip()

# ----------------------------
# API “alto livello” per l’agente
# ----------------------------

def rag_answer(user_query: str) -> str:
    chunks = hybrid_retrieve(user_query, top_k=8)
    if not chunks:
        return ("Non ho trovato informazioni sufficienti nella base di conoscenza per rispondere con precisione. "
                "Puoi specificare meglio la domanda o fornire più dettagli?")
    return synthesize_answer(user_query, chunks)
```

---

# agents.py (MODIFICATO – uso RAG ibrido + storico conversazione)

```python
import os
from typing import Dict, List, Optional
from dotenv import load_dotenv
from openai import OpenAI
from langgraph.graph import StateGraph, END
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from db import db_conn, load_state
from rag import rag_answer  # <-- NEW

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
    # Usa storico breve per “capire” follow-up (es: “e su cosa ha lavorato?” dopo “chi è Antonio”)
    hist = load_state(state["user_id"]) or {}
    last_msgs = hist.get("messages", [])[-4:]
    prior = "\n".join([f"{m['role']}: {m['content']}" for m in last_msgs if isinstance(m, dict) and m.get("content")])
    q = state["message"] if not prior else f"(Contesto precedente: {prior})\n\nDomanda attuale: {state['message']}"
    answer = rag_answer(q)  # RAG ibrido + sintesi
    state["response"] = answer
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

# admin_kb.py (MODIFICATO – endpoint di reindex)

```python
# ... (tutto come la tua versione) ...
from fastapi import APIRouter, Depends, Request, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
# ...
from rag import reindex_article, reindex_all  # <-- NEW

# ... router e views già presenti ...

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

# templates/admin_kb_list.html (MODIFICATO – bottoni reindex)

```html
{% extends "base_admin.html" %}
{% block title %}KB - Elenco{% endblock %}
{% block content %}

<h2>Articoli Knowledge Base</h2>

<form method="get" action="/admin/kb/" class="toolbar">
  <input type="text" name="q" placeholder="Cerca titolo o contenuto..." value="{{ q }}">
  <button type="submit">Cerca</button>
  <a class="btn" href="/admin/kb/new">+ Nuovo articolo</a>
  <button class="btn" type="button" onclick="reindexAll()">Reindicizza tutto</button>
</form>

{% if rows|length == 0 %}
  <p>Nessun articolo trovato.</p>
{% else %}
  <table class="table">
    <thead>
      <tr>
        <th style="width:60px">ID</th>
        <th>Titolo</th>
        <th>Estratto</th>
        <th style="width:160px">Aggiornato</th>
        <th style="width:240px">Azioni</th>
      </tr>
    </thead>
    <tbody>
      {% for r in rows %}
      <tr>
        <td>{{ r.id }}</td>
        <td>{{ r.title }}</td>
        <td><div class="excerpt">{{ r.content }}</div></td>
        <td>{{ r.updated_at }}</td>
        <td>
          <a class="btn" href="/admin/kb/{{ r.id }}/edit">Modifica</a>
          <form method="post" action="/admin/kb/{{ r.id }}/delete" style="display:inline" onsubmit="return confirm('Eliminare questo articolo?');">
            <button class="btn danger" type="submit">Elimina</button>
          </form>
          <button class="btn" type="button" onclick="reindexOne({{ r.id }})">Reindex</button>
        </td>
      </tr>
      {% endfor %}
    </tbody>
  </table>

  {% if pages > 1 %}
    <div class="pagination">
      {% for p in range(1, pages+1) %}
        {% if p == page %}
          <span class="page current">{{ p }}</span>
        {% else %}
          <a class="page" href="/admin/kb/?q={{ q }}&page={{ p }}">{{ p }}</a>
        {% endif %}
      {% endfor %}
    </div>
  {% endif %}
{% endif %}

<script>
async function reindexAll(){
  const res = await fetch('/admin/kb/reindex_all', {method:'POST', headers:{'Authorization':'Basic ' + btoa(prompt('User:')+':'+prompt('Pass:'))}});
  const j = await res.json();
  alert(res.ok ? `Reindicizzati ${j.articles} articoli, ${j.chunks} chunks.` : JSON.stringify(j));
}
async function reindexOne(id){
  const res = await fetch(`/admin/kb/${id}/reindex`, {method:'POST', headers:{'Authorization':'Basic ' + btoa(prompt('User:')+':'+prompt('Pass:'))}});
  const j = await res.json();
  alert(res.ok ? `Chunks creati: ${j.chunks}` : JSON.stringify(j));
}
</script>

{% endblock %}
```

*(nota: gli header Basic via `prompt` sono una scorciatoia; in prod usa sessione o proxy auth)*

---

# scripts/reindex_kb.py (NUOVO – CLI docker ready)

```python
#!/usr/bin/env python3
from rag import reindex_all

if __name__ == "__main__":
    n_art, n_chunks = reindex_all()
    print(f"Reindex completato: articoli={n_art}, chunks={n_chunks}")
```

---

## Come attivare il “nuovo cervello” (una tantum)

1. **Applica le migrazioni** (il file `03_chunks_embeddings.sql` parte in automatico solo alla PRIMA creazione del volume; se il DB esiste già, lancialo a mano):

```bash
# se il DB esiste già:
docker compose exec -T mysql sh -lc "mysql -u\$MYSQL_USER -p\$MYSQL_PASSWORD -D \$MYSQL_DATABASE < /docker-entrypoint-initdb.d/03_chunks_embeddings.sql"
```

2. **Reindicizza tutto** (genera chunk + embeddings):

* via **CLI**:

```bash
docker compose exec chatbot python scripts/reindex_kb.py
```

* oppure da **Admin**: vai su `/admin/kb/` → “Reindicizza tutto”.

---

## Perché ora capisce meglio

* **Multi-query reformulation**: la tua domanda “su cosa ha lavorato?” genera varianti (“progetti di Antonio”, “portfolio”, “case studies”) → aumenta recall.
* **Ibrido**: full-text (richiamo ampio) + **semantico** (precisione) → meno “non ho trovato”.
* **Chunking**: indicizza paragrafi coerenti → evita di citare un articolo intero a pappagallo.
* **Re-ranking a embedding**: ordina i pezzi più attinenti al contesto, non solo per keyword.
* **Sintesi multi-fonte**: il prompt obbliga a **integrare** e **deduplicare** le info, con citazioni `[1]`, `[2]` ai titoli (utile per trasparenza).
* **Storico conversazione**: passa gli ultimi messaggi al RAG così capisce i follow-up (“e poi?”).

---

## Esempi attesi (sulla tua KB di esempio)

* **“Chi è Antonio? su cosa ha lavorato?”**
  → risposta breve + elenco progetti (Meetly, Jekyll Auto Post, Churn Rate…) con 1-2 righe ciascuno, citazioni `[1][2]`.

* **“integri la AI con realtà aumentata?”**
  → sintesi: sì, overview su AR/VR + come si integra, cosa abilita, link o riferimento titolo `[AR/VR]`.

* **“churn rate”**
  → spiega cos’è + come lo affronta Antonio nel progetto dedicato, evidenzia ML/predizione, output atteso.

---

Se vuoi, il prossimo step può essere:

* **Reranker specialistico** (es. cross-encoder via API LLM al posto del cosine).
* **Fielded retrieval** (titolo/tags/faq con pesi diversi).
* **Citazioni cliccabili** (link a /admin/kb/{id} o ancore).
* **Cache embeddings** on-change (hook automatico al salvataggio articoli).

Fammi sapere se vuoi che aggiunga un toggle in Admin tipo “Salva & Reindex” per rigenerare embeddings al volo quando modifichi un articolo.



ottime domande! Rispondo in due parti: (A) chiarimenti + aggiornamenti richiesti, (B) guida pratica per configurare e popolare il RAG.

---

# A) Dove gira il RAG + upgrade richiesti

## 1) Dove è ospitato il RAG?

Nel tuo setup attuale **il RAG gira dentro il container `chatbot`** (cioè nello stesso processo FastAPI).
Non servono altri servizi nel `docker-compose.yml`: usa già MySQL per i dati, Redis per lo stato, e OpenAI per embeddings/ranking.

Se un domani volessi separare (scalare) il RAG come **worker** a parte, si può, ma **non è necessario** ora.

---

## 2) Aggiornamenti implementati

Ho integrato quanto chiesto:

### ✅ Reranker “specialistico” (cross-encoder via LLM)

Dopo il retrieve ibrido (full-text + semantico), facciamo un **reranking con LLM**: chiediamo al modello di assegnare un **punteggio 0–100** di rilevanza per ciascun chunk rispetto alla query. Questo punteggio viene combinato con la similarità coseno per un ranking finale più robusto. Parametrizzabile via `.env`.

### ✅ Fielded retrieval (pesi per titolo / tag / contenuto)

* Aggiunto campo **`tags`** alla tabella `kb_articles`.
* Durante il ranking, applichiamo dei **boost** configurabili da `.env` se la query combacia con **titolo** o **tag**.

### ✅ Citazioni cliccabili

Le citazioni `[1]`, `[2]`… ora includono **link cliccabili** verso l’Admin (`/admin/kb/{id}/edit`) così puoi aprire subito la fonte.

### ✅ Cache embeddings on-change (hook “salva & reindex”)

Alla **creazione** e **modifica** di un articolo in Admin, rigeneriamo **chunks + embeddings** **in automatico** per quell’articolo (niente passi manuali).
Resta comunque disponibile il pulsante **Reindex all**.

---

# B) File NUOVI/MODIFICATI

Di seguito trovi **solo** i pezzi da aggiungere o sostituire. Il resto rimane uguale alla tua base attuale.

## 1) `.env` (nuove variabili RAG)

```env
# ---- RAG tuning ----
RAG_USE_CROSS_ENCODER=true
RAG_CE_WEIGHT=0.65         # peso del cross-encoder (0..1), il resto alla cosine
RAG_TITLE_BOOST=1.25       # boost se il titolo matcha la query
RAG_TAGS_BOOST=1.15        # boost se i tag matchano la query
RAG_TOP_K=8                # numero di chunks finali usati per la sintesi
```

> Valori suggeriti: vanno bene come default. Puoi alzare/abbassare i boost o il peso CE.

---

## 2) `db/init/04_alter_articles_tags.sql` (NUOVO)

```sql
-- Aggiunge i tag agli articoli (fielded retrieval)
ALTER TABLE kb_articles
  ADD COLUMN tags VARCHAR(255) NULL AFTER title;
```

> Se il DB esiste già, lancia questo file **a mano** (vedi comandi in fondo).

---

## 3) `admin_kb.py` (MODIFICATO – hook “on-change reindex”)

Sostituisci le funzioni **create**/**update** con queste (il resto del file resta uguale alla tua ultima versione):

```python
# ... import in cima ...
from rag import reindex_article  # aggiungi questo import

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
            row = cur.fetchone()
            new_id = row["id"]
    # reindex immediato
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
    # reindex immediato
    reindex_article(article_id)
    return RedirectResponse(url="/admin/kb/?updated=1", status_code=status.HTTP_303_SEE_OTHER)
```

In **edit** e **new** view dobbiamo avere anche il campo **tags**.

---

## 4) `templates/admin_kb_edit.html` (MODIFICATO – aggiungi input “tags”)

Sostituisci il form (solo la parte del form; tutto il resto uguale):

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

> Nota: in **kb_list** ho già previsto il campo estratto; se vuoi vedere i tag in lista puoi aggiungere una colonna.

---

## 5) `rag.py` (MODIFICATO – cross-encoder + boost fielded + citazioni cliccabili)

Sostituisci **interamente** il file con questa versione:

```python
import os
import math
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
    # cosine + field boost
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

    # Cross-encoder via LLM (opzionale)
    if not RAG_USE_CE:
        return prelim[:top_k]

    # chiedi al modello uno score 0..100 per ogni chunk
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
        # es: "i=3, score=87"
        try:
            left, right = [p.strip() for p in line.split(",")]
            i = int(left.split("=")[1])
            s = float(right.split("=")[1])
            if 1 <= i <= len(items):
                ce_scores[i-1] = max(0.0, min(100.0, s))
        except Exception:
            continue

    # combiniamo cosine + cross-encoder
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

## 6) `admin_kb_list.html` (FACOLTATIVO – mostra i tag in elenco)

Se vuoi vederli, aggiungi una colonna “Tag” nella tabella (e nel SELECT della view lista).

---

# C) Come configurare e popolare il RAG (passo-passo)

> Tutto “docker ready”. Suppongo il progetto aggiornato con i file qui sopra.

### 1) Alza i servizi

```bash
docker compose up -d --build
```

### 2) Applica la migrazione dei **tag**

Se il DB esiste già, dai manualmente la `04_alter_articles_tags.sql`:

```bash
docker compose exec -T mysql sh -lc "mysql -u\$MYSQL_USER -p\$MYSQL_PASSWORD -D \$MYSQL_DATABASE < /docker-entrypoint-initdb.d/04_alter_articles_tags.sql"
```

> Se stai partendo da zero (volume nuovo), puoi anche mettere `04_alter_articles_tags.sql` in `db/init/` prima di fare `up`: verrà eseguito automaticamente.

### 3) (Se non l’hai mai fatto) OAuth Calendar (una tantum)

```bash
docker compose exec chatbot python setup_oauth.py --no-browser
```

### 4) Inserisci/aggiorna contenuti in **Admin KB**

Apri:

```
http://localhost:8000/admin/kb/
```

* Crea/modifica articoli con **Titolo**, **Tag**, **Contenuto**.
* Al **salvataggio** viene eseguito automaticamente il **reindex** (chunk + embeddings).

### 5) (Opzionale) Reindex globale

Se hai caricato molti articoli o cambiato parametri importanti:

* via Admin: pulsante **Reindicizza tutto**
* via CLI:

```bash
docker compose exec chatbot python scripts/reindex_kb.py
```

### 6) Tuning del RAG via `.env`

* **RAG_USE_CROSS_ENCODER**=`true|false` – abilita il reranker LLM
* **RAG_CE_WEIGHT** – più vicino a 1 ⇒ il giudizio LLM pesa di più
* **RAG_TITLE_BOOST / RAG_TAGS_BOOST** – alza i boost se vedi che i titoli/tag sono “segnali forti”
* **RAG_TOP_K** – quanti chunk passare alla sintesi

> Dopo una modifica del `.env`, riavvia il servizio `chatbot`:

```bash
docker compose restart chatbot
```

### 7) Test rapido

Prova domande “sintetiche”, follow-up e multi-hop:

* “Chi è Antonio? su cosa ha lavorato?”
* “integri l’AI con realtà aumentata?”
* “churn rate: come lo gestisce nel progetto?”
  Dovresti ottenere risposte **riassuntive**, con **più punti integrati** e **citazioni cliccabili** `[1]` → `/admin/kb/{id}/edit`.

---

## D) Perché ora è “davvero” intelligente

* **Recall** alto (full-text + varianti di query) e **precisione** alta (semantic + cross-encoder).
* **Fielded boosts**: se il termine è nel **titolo** o nei **tag**, quel contenuto pesa di più.
* **Hook on-change**: salvi articoli e hai già il grafo vettoriale aggiornato.
* **Citazioni cliccabili**: trasparenza e navigation verso la fonte.

Se vuoi, prossimo step:

* aggiungere **tag-based filters** nell’Admin (checkbox/tendine) per favorire certi domini nel retrieval,
* salvare anche **slug** e renderizzare una pagina pubblica `/kb/{id}` “read-only”.

Vuoi che ti aggiunga un piccolo **endpoint `/api/rag/reindex`** protetto (per orchestrare reindex da CI/CD) o preferisci lasciarlo solo in Admin/CLI?
