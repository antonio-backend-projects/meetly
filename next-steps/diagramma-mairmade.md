perfetto — ecco dei flowchart/sequence diagram **mermaid** per visualizzare l’architettura e i flussi principali. Puoi copiare i blocchi direttamente nel README o in una wiki: i renderer Mermaid li mostreranno come grafici.

---

# Architettura generale

```mermaid
flowchart LR
  subgraph Browser
    UI[Widget Chat<br/>/static/chat.js]
    AdminUI[Admin KB<br/>/admin/kb/*]
  end

  subgraph FastAPI [Container: chatbot]
    API[main.py FastAPI]
    Chat[chat.py<br/>/api/chat]
    Cal[calendar_api.py<br/>/api/calendar/*]
    Admin[admin_kb.py<br/>/admin/kb/*]
    Auth[auth.py / admin_auth.py]
    Agents[agents.py<br/>Intent Router + Support Agent]
    RAG[rag.py<br/>Hybrid Retrieval + CE Reranker]
    DBM[db.py<br/>MySQL+Redis helpers]
    Tpl[Jinja2 Templates<br/>templates/*]
    Mail[mailer.py]
  end

  subgraph Data
    Redis[(Redis)]
    MySQL[(MySQL)]
    subgraph MySQL DB
      A1[kb_articles<br/>id,title,tags,content,updated_at]
      A2[kb_chunks<br/>id,article_id,chunk_index,content]
      A3[kb_embeddings<br/>id,chunk_id,embedding]
    end
  end

  subgraph External APIs
    OAI[(OpenAI API<br/>chat+embeddings)]
    GCal[(Google Calendar API)]
    SMTP[(SMTP/SendGrid)]
  end

  UI -->|XHR /api/chat| Chat
  UI -->|XHR /api/calendar/*| Cal
  AdminUI -->|HTTP Basic| Admin
  Admin --- Auth
  Chat --- Agents
  Agents --- RAG
  RAG --- DBM
  DBM --- MySQL
  Chat --- DBM
  DBM --- Redis
  Cal --> GCal
  Chat --> Mail --> SMTP
  RAG --> OAI
  Agents --> OAI
  Cal --> GCal

```

---

# Flusso: messaggistica utente (routing → supporto RAG o booking)

```mermaid
sequenceDiagram
  participant U as Browser Widget
  participant C as /api/chat (chat.py)
  participant AG as agents.py (Router)
  participant SG as Support Agent
  participant R as rag.py
  participant DB as MySQL + Redis
  participant OA as OpenAI API
  participant CL as calendar_api.py
  participant GC as Google Calendar
  participant ML as mailer.py (SMTP/SendGrid)

  U->>C: POST /api/chat {user_id, message}
  C->>DB: load_state(user_id) (Redis)
  C->>AG: classify_intent(message)
  AG->>OA: LLM classify (booking vs support)
  OA-->>AG: "support" | "booking"

  alt Support
    AG->>SG: dispatch support node(message, short history)
    SG->>R: rag_answer(query with short context)
    R->>DB: hybrid_retrieve() (FT + chunks + embeddings)
    R->>OA: embeddings(query)
    R->>DB: scan embeddings batches
    R->>OA: cross-encoder via chat (rerank)
    R->>OA: synthesis prompt (multi-doc)
    OA-->>R: answer
    R-->>SG: final answer
    SG-->>C: answer
    C->>DB: save_state(user_id, history) (Redis)
    C-->>U: risposta sintetica con citazioni [1][2] (cliccabili)
  else Booking
    C->>C: estrazione euristica name/email/date/time
    C->>CL: check_availability(date,time)
    CL->>GC: freebusy.query
    GC-->>CL: busy / free
    alt free
      C-->>U: riepilogo + richiesta conferma
      U->>C: "sì"
      C->>CL: create_appointment(...)
      CL->>GC: events.insert (Meet link)
      GC-->>CL: event + meet link
      C->>ML: send_confirmation_email(...)
      ML->>SMTP: SMTP send
      C->>DB: reset state (TTL breve)
      C-->>U: conferma + link Meet
    else busy
      C->>CL: get_available_slots_for_day / suggest
      CL->>GC: freebusy scanning
      C-->>U: alternative vicine / giornata
    end
  end
```

---

# Flusso: retrieval & risposta intelligente (RAG 2.0)

```mermaid
flowchart TB
  Q["Domanda utente + breve contesto"] --> MQ["Multi-Query Reformulation\n(LLM: 2 varianti)"]
  MQ --> FT["Recall: FULLTEXT su kb_articles\n→ set di chunks correlati"]
  Q --> SEM["Precision: Semantic Search su embeddings\n→ top-k chunks"]
  FT --> MR["Merge + Dedup"]
  SEM --> MR
  MR --> RB["Re-ranking preliminare\nCosine(query,chunk-emb) × Field Boosts\n(TITLE_BOOST, TAGS_BOOST)"]
  RB --> CE{"Reranker CE\n(LLM scoring 0..100)?"}
  CE -- sì --> CF["Combine Score\n(1-α)*cosine + α*ce"]
  CE -- no --> CF["Use cosine rank"]
  CF --> TOPK["Seleziona K finali"]
  TOPK --> SYN["Sintesi multi-documento (LLM)\nrisposta coerente + citazioni cliccabili"]
```

**Fielded retrieval**: se la query matcha parole in **title** o **tags**, il punteggio cosine riceve un moltiplicatore (`TITLE_BOOST`/`TAGS_BOOST`).
**CE Reranker**: il modello valuta ogni chunk rispetto alla domanda, restituendo un punteggio 0–100. Il finale è una fusione pesata (`RAG_CE_WEIGHT`).

---

# Flusso: Admin KB (CRUD + reindex on-change)

```mermaid
sequenceDiagram
  participant A as Admin Browser
  participant AK as /admin/kb/* (admin_kb.py)
  participant DB as MySQL
  participant R as rag.py
  A->>AK: GET /admin/kb/ (Basic Auth)
  AK->>DB: SELECT kb_articles (lista)
  DB-->>AK: rows
  AK-->>A: HTML lista

  A->>AK: POST /admin/kb/create {title,tags,content}
  AK->>DB: INSERT kb_articles
  AK->>R: reindex_article(id)  %% HOOK on-change
  R->>DB: DELETE old chunks/emb
  R->>DB: INSERT kb_chunks + kb_embeddings
  AK-->>A: redirect /admin/kb/?created=1

  A->>AK: POST /admin/kb/{id}/update {title,tags,content}
  AK->>DB: UPDATE kb_articles
  AK->>R: reindex_article(id)  %% HOOK on-change
  R->>DB: rebuild chunks + embeddings
  AK-->>A: redirect /admin/kb/?updated=1
```

---

# Schema (tabelle rilevanti)

```mermaid
erDiagram
  kb_articles {
    INT id
    VARCHAR title
    VARCHAR tags
    MEDIUMTEXT content
    DATETIME updated_at
  }

  kb_chunks {
    INT id
    INT article_id
    INT chunk_index
    MEDIUMTEXT content
    DATETIME updated_at
  }

  kb_embeddings {
    INT id
    INT chunk_id
    JSON embedding
    DATETIME updated_at
  }

  kb_articles ||--o{ kb_chunks : "1:N"
  kb_chunks ||--|| kb_embeddings : "1:1"
```

---

# Integrazioni esterne

```mermaid
flowchart LR
  Chat[chat.py] -- embeddings, reranker, synthesis --> OAI[(OpenAI API)]
  Chat -- email conferma --> SMTP[(SMTP/SendGrid)]
  calendar_api -- events.insert/freebusy --> GCal[(Google Calendar API)]
```

---

## Come “si parlano” gli strumenti

* **Widget frontend** → chiama **/api/chat** (messaggi) e **/api/calendar/** (slots/check).
* **/api/chat**:

  * usa **Redis** per **stato conversazione** (TTL 2h),
  * invoca **agents.py** per **routing** (‘support’ vs ‘booking’),
  * se ‘support’: chiama **rag.py** (ibrido FT+Sem + CE + sintesi),
  * se ‘booking’: chiama **calendar_api.py** (freebusy + insert Meet) e **mailer.py**.
* **rag.py** usa **MySQL** (kb_articles/chunks/embeddings) e **OpenAI** (embeddings, reranker, sintesi).
* **/admin/kb** (HTTP Basic) gestisce CRUD su **kb_articles** e al **salvataggio** lancia `reindex_article()` (chunk+embeddings).
* **calendar_api.py** gestisce OAuth e dialoga con **Google Calendar** per disponibilità e creazione evento (Meet incluso).

---

## Mini guida: configurare & popolare il RAG

1. **Variabili `.env`** (già impostate):

```
OPENAI_API_KEY=...
EMBEDDINGS_MODEL=text-embedding-3-small
RAG_USE_CROSS_ENCODER=true
RAG_CE_WEIGHT=0.65
RAG_TITLE_BOOST=1.25
RAG_TAGS_BOOST=1.15
RAG_TOP_K=8
```

2. **Tabelle**: se parti da zero, i file in `db/init/` creano tutto.
   Se hai già il DB, applica eventuali migration:

```bash
# tags su kb_articles
docker compose exec -T mysql sh -lc "mysql -u\$MYSQL_USER -p\$MYSQL_PASSWORD -D \$MYSQL_DATABASE < /docker-entrypoint-initdb.d/04_alter_articles_tags.sql"
# (se non esistono) chunks/embeddings
docker compose exec -T mysql sh -lc "mysql -u\$MYSQL_USER -p\$MYSQL_PASSWORD -D \$MYSQL_DATABASE < /docker-entrypoint-initdb.d/03_chunks_embeddings.sql"
```

3. **Popola articoli** da Admin:

* Apri `http://localhost:8000/admin/kb/` (Basic Auth: `ADMIN_USER`/`ADMIN_PASS`)
* Clicca **+ Nuovo articolo** → compila **Titolo**, **Tag** (comma-separated), **Contenuto** (anche markdown).
* Al **Salva**: scatta l’**indexing** automatico (chunk + embeddings).

4. **Reindex globale** (opzionale):

```bash
# via CLI
docker compose exec chatbot python scripts/reindex_kb.py
# oppure da Admin: "Reindicizza tutto"
```

5. **Test** dalla chat:

* “Chi è Antonio? su cosa ha lavorato?”
* “integri la AI con realtà aumentata?”
* “churn rate: come lo affronta?”

Vedrai risposte **integrate**, con citazioni tipo `[1]` che diventano link a `/admin/kb/{id}/edit`.

---

Se vuoi, posso aggiungere:

* **/api/rag/reindex** protetto (per CI),
* **filtri per tag** lato retrieval (es: boost/tag preferiti o esclusioni),
* **pulsante “Salva & Reindex”** esplicito in Admin (oltre al hook automatico),
* **pagina pubblica /kb/{id}** read-only per condividere le fonti fuori dall’admin.


# come faccio a rendere i flowchart che mi hai mandato in immagini?

Ci sono varie strade — rapide e “docker-ready”. Scegline una:

---

## 1) Via **Docker** (niente installazioni locali)

Usa il CLI ufficiale di Mermaid dentro un container.

1. Salva ciascun diagramma in file `.mmd` (es. `diagrams/arch.mmd`, `diagrams/chat-flow.mmd`, ecc.).
   Copia dentro il file **solo** il blocco mermaid, senza i backtick.

2. Genera PNG/SVG:

**macOS/Linux**

```bash
mkdir -p diagrams/out
docker run --rm \
  -v "$PWD/diagrams:/data" \
  ghcr.io/mermaid-js/mermaid-cli:latest \
  mmdc -i arch.mmd -o out/arch.png  -t neutral -b transparent --scale 2
docker run --rm -v "$PWD/diagrams:/data" ghcr.io/mermaid-js/mermaid-cli:latest mmdc -i chat-flow.mmd -o out/chat-flow.svg -t neutral
```

**Windows (PowerShell)**

```powershell
mkdir diagrams\out
docker run --rm -v "${PWD}\diagrams:/data" ghcr.io/mermaid-js/mermaid-cli:latest `
  mmdc -i arch.mmd -o out/arch.png -t neutral -b transparent --scale 2
```

Opzioni utili:

* `-o out/file.svg|png|pdf`
* `-t neutral|forest|default` (tema)
* `-b transparent|white` (sfondo)
* `--scale 2` (PNG HiDPI)

---

## 2) Via **Node.js** (installando il CLI)

```bash
npm i -g @mermaid-js/mermaid-cli
mmdc -i diagrams/arch.mmd -o diagrams/out/arch.png -t neutral -b transparent --scale 2
```

---

## 3) **VS Code**

* Apri il file `.mmd`.
* Estensione consigliata: “**Mermaid Markdown Syntax Highlighting**” o usa l’anteprima integrata (VS Code supporta Mermaid nel preview Markdown).
* Tasto destro → “Export as PNG/SVG”.

---

## 4) **Mermaid Live Editor** (super veloce)

* Vai su mermaid.live
* Incolla il codice → Export → PNG/SVG.

---

## 5) Automazione “docker-ready” per tutti i diagrammi

Crea uno script che converte *tutti* i `.mmd` in `diagrams/out/`.

**scripts/build-diagrams.sh**

```bash
#!/usr/bin/env bash
set -euo pipefail
IN_DIR="${1:-diagrams}"
OUT_DIR="$IN_DIR/out"
mkdir -p "$OUT_DIR"

for f in "$IN_DIR"/*.mmd; do
  [ -e "$f" ] || continue
  base="$(basename "$f" .mmd)"
  echo "Rendering $f → $OUT_DIR/$base.png"
  docker run --rm -v "$PWD/$IN_DIR:/data" ghcr.io/mermaid-js/mermaid-cli:latest \
    mmdc -i "$base.mmd" -o "out/$base.png" -t neutral -b transparent --scale 2
done
```

```bash
chmod +x scripts/build-diagrams.sh
./scripts/build-diagrams.sh
```

---

## Dove mettere i file `.mmd` dei diagrammi che ti ho passato

Esempio struttura:

```
diagrams/
  arch.mmd          # Architettura generale
  chat-seq.mmd      # Sequence chat routing
  rag-flow.mmd      # Pipeline RAG 2.0
  admin-crud.mmd    # Admin CRUD + reindex
  schema.mmd        # Schema tabelle
```

Poi esegui uno dei metodi sopra per ottenere le immagini (`diagrams/out/*.png|svg`).

---

### Mini-tips qualità

* Per documenti/README web → **SVG** (scalabile, leggero).
* Per slide o embedding in app → **PNG** con `--scale 2` o `3`.
* Usa `-t neutral` per look pulito, `-b transparent` per sfondo trasparente.

Se vuoi, posso aggiungere al progetto un piccolo **Makefile** o uno script npm (`"render:diagrams"`) e includere le versioni `.mmd` dei flussi già pronte.
