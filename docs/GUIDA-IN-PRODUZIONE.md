perfetto — qui sotto hai una **guida end-to-end** per mettere online il chatbot su un **Raspberry Pi** dietro **Cloudflare Tunnel**, limitare l’API al solo dominio configurato, caricare/indicizzare la **Knowledge Base**, e integrare il **frontend** nel sito.

---

# 1) Preparazione Raspberry Pi

```bash
# Aggiorna sistema
sudo apt update && sudo apt upgrade -y

# Installa Docker + Compose plugin
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker
docker --version
docker compose version
```

Clona il progetto sul Pi (es. in `~/chatbot-atrento.net`):

```bash
cd ~
git clone <repo> chatbot-atrento.net
cd chatbot-atrento.net
```

Crea `.env` (base sicura):

```bash
cp .env.example .env
```

Compila **obbligatori** (esempio):

```dotenv
# OpenAI
OPENAI_API_KEY=sk-xxxxxxxxxxxxxxxxxxxxxxxx
OPENAI_MODEL=gpt-4o-mini
EMBEDDINGS_MODEL=text-embedding-3-small

# DB
DB_HOST=mysql
DB_PORT=3306
DB_NAME=knowledge_base
DB_USER=kb_user
DB_PASSWORD=kb_pass

# Admin
ADMIN_USER=admin
ADMIN_PASSWORD=<scegli-una-password>

# CORS (limita al tuo dominio)
CORS_ALLOWED_ORIGINS=https://bot.tuodominio.it,https://www.tuodominio.it

# Booking (opzionale, consigliato in Italia)
BOOKING_FUTURE_BIAS=true
```

> **Nota sicurezza rete:** nel `docker-compose.yml` mappa l’API solo su loopback così è raggiungibile **solo** da cloudflared:

```yaml
services:
  chatbot:
    ports:
      - "127.0.0.1:8000:8000"   # NON esporre su 0.0.0.0
```

---

# 2) Cloudflare Tunnel (subdominio es. `bot.tuodominio.it`)

Installa **cloudflared** (Debian/Ubuntu/RPi):

```bash
sudo mkdir -p /etc/apt/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /etc/apt/keyrings/cloudflare-main.gpg >/dev/null
echo "deb [signed-by=/etc/apt/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared $(lsb_release -cs) main" | \
  sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt update && sudo apt install -y cloudflared
```

Crea tunnel, autentica e punta il DNS:

```bash
cloudflared tunnel login
cloudflared tunnel create chatbot-atrento
cloudflared tunnel list   # prendi il TUNNEL ID
cloudflared tunnel route dns chatbot-atrento bot.tuodominio.it
```

Crea `~/.cloudflared/config.yml`:

```yaml
tunnel: <TUNNEL_ID>
credentials-file: /home/pi/.cloudflared/<TUNNEL_ID>.json
ingress:
  - hostname: bot.tuodominio.it
    service: http://localhost:8000    # FastAPI in container esposto su 127.0.0.1:8000
  - service: http_status:404
```

Installa come servizio:

```bash
sudo cloudflared service install
sudo systemctl enable --now cloudflared
systemctl status cloudflared
```

> Con questa architettura:
>
> * Il backend ascolta **solo** su `127.0.0.1`.
> * Internet passa **solo** da `bot.tuodominio.it` via Cloudflare.
> * Con **CORS** permetti richieste **solo** dal/i dominio/i che decidi.

---

# 3) Avvio stack Docker

Controlla il `docker-compose.yml` (servizi `mysql`, `redis`, `chatbot`). Imposta **restart**:

```yaml
    restart: unless-stopped
```

Avvia:

```bash
docker compose pull    # se usi immagini prebuild
docker compose build   # se compili localmente
docker compose up -d
docker compose logs -f
```

Health-check:

```bash
curl -s http://127.0.0.1:8000/health
# -> {"status":"ok"}
```

---

# 4) Limitare l’API al dominio (CORS)

Il progetto usa FastAPI + CORSMiddleware. Con `CORS_ALLOWED_ORIGINS` in `.env`:

```
CORS_ALLOWED_ORIGINS=https://bot.tuodominio.it,https://www.tuodominio.it
```

Riavvia per applicarlo:

```bash
docker compose restart chatbot
```

> **Extra blindatura (opzionale):**
>
> * Lascia il bind su `127.0.0.1:8000` (già fatto).
> * In Cloudflare puoi aggiungere regole WAF per limitare metodi/percorsi (`/api/*`).
> * Proteggi `/admin/*` con basic-auth già previsto (ADMIN_USER/PASS).

---

# 5) Google Calendar OAuth (booking)

Prepara le credenziali Google (web app) e metti `credentials.json` nella cartella prevista (es. `./google/credentials.json`, montata nel container). Poi:

1. Apri dal browser:
   `https://bot.tuodominio.it/api/calendar/authenticate`
2. Completa il flow Google → genera `token.json` (persistito nel volume).
3. Test rapido:

```bash
curl -s -X POST https://bot.tuodominio.it/api/chat/ \
  -H 'Content-Type: application/json' \
  -d '{"user_id":"test","message":"Voglio prenotare il 2025-10-02 alle 11"}'
```

---

# 6) Caricamento & indicizzazione Knowledge Base

### a) Crea tabelle e colonne

Se non l’hai già fatto:

```bash
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/03_chunks_embeddings.sql

docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/04_alter_articles_tags.sql
```

### b) Seed esteso (quello che abbiamo preparato)

```bash
docker compose exec -T mysql \
  mysql -ukb_user -pkb_pass -D knowledge_base < db/init/06_seed_kb_from_site.sql
```

### c) Reindex

Se il codice fa già reindex automatico su create/update, sei a posto. In caso di **bulk** iniziale:

```bash
docker compose exec chatbot python scripts/reindex_kb.py
```

### d) Pannello KB

* Vai su `https://bot.tuodominio.it/admin/kb/`
* Login con `ADMIN_USER / ADMIN_PASSWORD`
* Crea/modifica articoli → (il reindex viene eseguito)
* Pulsante **Reindex** se vuoi forzare manualmente.

---

# 7) Integrazione frontend nel tuo sito

## Opzione A — Carichi CSS/JS dal **bot subdomain** (consigliato)

Nel sito (es. `www.tuodominio.it`) aggiungi:

```html
<link rel="stylesheet" href="https://bot.tuodominio.it/static/chat.css">
<script>
  window.__CHATBOT_CONFIG__ = {
    apiBaseUrl: 'https://bot.tuodominio.it/api'  // forza cross-origin corretto
  };
</script>
<script defer src="https://bot.tuodominio.it/static/chat.js"></script>
```

E incolla il markup del widget dove vuoi (spesso in fondo al `<body>`):

```html
<button id="chat-button" class="chat-button">Chat</button>

<div id="chat-modal" class="chat-modal">
  <div class="chat-header">
    <span>Assistenza & Prenotazioni</span>
    <span id="close-chat" class="close-button">&times;</span>
  </div>
  <div id="chat-messages" class="chat-messages"></div>
  <div class="chat-input-container">
    <input id="user-input" type="text" placeholder="Scrivi un messaggio..." />
    <button id="send-button">Invia</button>
  </div>
</div>
```

> Grazie a `CORS_ALLOWED_ORIGINS` l’API accetterà richieste **solo** da `https://www.tuodominio.it` (e dal bot host se serve).

## Opzione B — Script “loader” unico (iniezione automatica)

Se preferisci **un solo tag** da incollare nel sito, puoi creare uno script `widget-loader.js` (servito da `bot.tuodominio.it`) che inietta dinamicamente markup + CSS + JS. (Se ti serve, posso fornirti il file già pronto.)

---

# 8) Test end-to-end

* **Ping**: `curl -s https://bot.tuodominio.it/health`
* **RAG**: fai domande su contenuti KB e verifica risposte concise.
* **Booking**:

  * “Mi chiamo Mario Rossi, email mario@… prenota 2025-10-02 alle 11”.
  * Verifica proposte alternative e conferma finale → link Meet.
* **CORS**: apri la console sul sito. Chiama `fetch('https://bot.tuodominio.it/api/chat/',...)`: deve rispondere; da un altro dominio **non autorizzato**, deve bloccare.

---

# 9) Avvio automatico all’accensione

* Docker è già gestito come servizio. Aggiungi `restart: unless-stopped` in compose.
* Cloudflare Tunnel è un servizio systemd già attivo:

```bash
sudo systemctl enable cloudflared
sudo systemctl enable docker
```

---

# 10) Manutenzione & sicurezza (essenziali)

* **Aggiorna dipendenze**: `docker compose pull && docker compose up -d`
* **Backup DB**:

  ```bash
  docker compose exec -T mysql mysqldump -ukb_user -pkb_pass knowledge_base \
    > ~/kb_backup_$(date +%F).sql
  ```
* **Rotazione chiavi**: cambia periodicamente `OPENAI_API_KEY`, `ADMIN_PASSWORD`.
* **Log**: `docker compose logs -f chatbot` (risposte lente? guarda rete, embeddings, RAG).
* **WAF Cloudflare** (opz.): limita metodi su `/api/*`, aumenta sicurezza admin su `/admin/*`.

---

## Riassunto variabili chiave

* `OPENAI_API_KEY`, `OPENAI_MODEL`, `EMBEDDINGS_MODEL`
* `DB_*`
* `ADMIN_USER`, `ADMIN_PASSWORD`
* `CORS_ALLOWED_ORIGINS` → **metti solo** i domini abilitati (`https://bot.tuodominio.it,https://www.tuodominio.it`)
* `BOOKING_FUTURE_BIAS=true` (parsing date “italiano”)
* Credenziali Google (`credentials.json`) + token generato con `/api/calendar/authenticate`

---

Se vuoi, posso prepararti:

* uno **`widget-loader.js`** “drop-in” (un solo `<script>` sul tuo sito);
* un **Makefile** con target `make deploy`, `make seed-kb`, `make reindex`;
* un set di **regole Cloudflare WAF** suggerite per `/api/*` e `/admin/*`.
