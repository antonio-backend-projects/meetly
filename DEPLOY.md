# Guida al Deploy del Chatbot

Questa guida fornisce istruzioni dettagliate per il deployment del chatbot in diversi ambienti.

## Prerequisiti

Prima di iniziare il deployment, assicurati di avere:

1. Accesso a un server Linux (Ubuntu 20.04+ consigliato) o utilizzare un servizio cloud
2. Docker e Docker Compose installati sul server
3. Un dominio (opzionale ma consigliato)
4. Accesso alle credenziali descritte nel README.md

## Deployment con Docker Compose (Consigliato)

### 1. Preparazione del server

Connettiti al tuo server e clona il repository:

```bash
git clone <url-del-repository>
cd chatbot-atrento.net
```

### 2. Configurazione dell'applicazione

Crea il file `.env`:

```bash
cp .env.example .env
```

Modifica il file `.env` con i tuoi valori:

```bash
nano .env
```

Assicurati che i seguenti parametri siano configurati correttamente:
- `OPENAI_API_KEY`
- `CHATBOT_API_TOKEN` (genera un token sicuro)
- Credenziali Google Calendar OAuth2
- Configurazione SMTP

### 3. Configurazione delle credenziali OAuth2

A differenza del precedente approccio con Service Account, ora utilizziamo OAuth2:

1. Copia le credenziali OAuth2 nel file `.env`:
   - `GOOGLE_CLIENT_ID`
   - `GOOGLE_CLIENT_SECRET`
   - `GOOGLE_PROJECT_ID`

2. Avvia i container e configura l'autenticazione OAuth2:
   ```bash
   # Avvia i container
   docker-compose up -d
   
   # Esegui l'autenticazione OAuth2 dall'interno del container
   docker-compose exec chatbot python setup_oauth.py
   ```
   
3. Segui le istruzioni nel browser per autorizzare l'accesso al tuo calendario

### 4. Avvio del servizio

L'applicazione dovrebbe essere già in esecuzione dopo l'autenticazione. Verifica che i container siano in esecuzione:

```bash
docker-compose ps
```

L'applicazione dovrebbe essere accessibile su `http://TUO_SERVER_IP:8000`

## Deployment su Piattaforme Cloud

### Heroku

1. Crea un account Heroku e installa Heroku CLI
2. Accedi a Heroku:
   ```bash
   heroku login
   ```
3. Crea una nuova app:
   ```bash
   heroku create nome-app
   ```
4. Imposta le variabili di ambiente:
   ```bash
   heroku config:set OPENAI_API_KEY=tua_api_key
   heroku config:set CHATBOT_API_TOKEN=tuo_token
   heroku config:set GOOGLE_CLIENT_ID=tuo_client_id
   heroku config:set GOOGLE_CLIENT_SECRET=tuo_client_secret
   heroku config:set GOOGLE_PROJECT_ID=tuo_project_id
   heroku config:set GOOGLE_CALENDAR_ID=tuo_calendar_id
   # ... altre variabili SMTP
   ```
5. Per il token OAuth2, puoi caricarlo come file:
   ```bash
   heroku config:set GOOGLE_OAUTH_TOKEN="$(cat credentials/token.json)"
   ```
6. Deploy dell'app:
   ```bash
   git push heroku main
   ```

### Google Cloud Run

1. Installa Google Cloud SDK
2. Autenticati:
   ```bash
   gcloud auth login
   ```
3. Imposta il progetto:
   ```bash
   gcloud config set project NOME_PROGETTO
   ```
4. Costruisci l'immagine:
   ```bash
   gcloud builds submit --tag gcr.io/NOME_PROGETTO/chatbot
   ```
5. Per il deploy, dovrai gestire il token OAuth2 come secrets:
   ```bash
   gcloud secrets create chatbot-google-token --data-file=credentials/token.json
   ```
6. Deploy con secrets:
   ```bash
   gcloud run deploy --image gcr.io/NOME_PROGETTO/chatbot --platform managed
   ```

## Configurazione SSL/HTTPS

Per abilitare HTTPS, consigliamo di utilizzare un reverse proxy come Nginx con Let's Encrypt.

### Con Caddy (più semplice)

1. Installa Caddy:
   ```bash
   sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
   curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
   curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
   sudo apt update
   sudo apt install caddy
   ```

2. Configura Caddy creando `/etc/caddy/Caddyfile`:
   ```
   tuo-dominio.com {
       reverse_proxy localhost:8000
   }
   ```

3. Riavvia Caddy:
   ```bash
   sudo systemctl restart caddy
   ```

### Con Nginx e Let's Encrypt

1. Installa Nginx:
   ```bash
   sudo apt update
   sudo apt install nginx
   ```

2. Configura Nginx creando `/etc/nginx/sites-available/chatbot`:
   ```nginx
   server {
       listen 80;
       server_name tuo-dominio.com;

       location / {
           proxy_pass http://localhost:8000;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
       }
   }
   ```

3. Abilita la configurazione:
   ```bash
   sudo ln -s /etc/nginx/sites-available/chatbot /etc/nginx/sites-enabled/
   sudo nginx -t
   sudo systemctl reload nginx
   ```

4. Installa Certbot e ottieni il certificato:
   ```bash
   sudo apt install certbot python3-certbot-nginx
   sudo certbot --nginx -d tuo-dominio.com
   ```

## Monitoraggio e Manutenzione

### Visualizzazione dei log

Visualizza i log dell'applicazione:

```bash
docker-compose logs -f
```

Visualizza i log di chat specifici:

```bash
tail -f logs/chat.log
```

### Aggiornamento dell'applicazione

Per aggiornare l'applicazione:

1. Scarica le ultime modifiche:
   ```bash
   git pull
   ```
2. Ricostruisci e riavvia i container:
   ```bash
   docker-compose down
   docker-compose up --build -d
   ```

### Gestione del token OAuth2

Il token OAuth2 ha una scadenza e potrebbe necessitare di rinnovo:

1. Controlla la scadenza del token:
   ```bash
   # Dal container
   docker-compose exec chatbot python -c "import json; token=json.load(open('credentials/token.json')); print('Scade il:', token.get('expiry', 'N/A'))"
   ```

2. Se il token è scaduto, rigeneralo:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```

### Backup

Esegui backup regolari dei seguenti elementi:

1. File `.env`
2. Directory `credentials/` (soprattutto `token.json`)
3. File di log in `logs/`
4. Configurazioni Nginx/Caddy se utilizzate

## Sicurezza

### Best practices

1. Non esporre mai le API keys nel frontend
2. Utilizza HTTPS in produzione
3. Aggiorna regolarmente le dipendenze Docker
4. Limita l'accesso alle porte necessarie
5. Utilizza token complessi per l'autenticazione API
6. Proteggi il file `credentials/token.json` come un segreto

### Aggiornamento delle dipendenze

Per aggiornare le dipendenze Python:

1. Genera un nuovo requirements.txt con versioni aggiornate:
   ```bash
   pip list --outdated --format=freeze | grep -v '^\-e' | cut -d = -f 1 > requirements-new.txt
   ```
2. Aggiorna il file requirements.txt
3. Ricostruisci l'immagine Docker:
   ```bash
   docker-compose build --no-cache
   ```

## Risoluzione dei problemi

### Problemi comuni

1. **L'applicazione non si avvia:**
   - Verifica che tutte le variabili d'ambiente siano impostate
   - Controlla che il file `credentials/token.json` sia presente e valido
   - Controlla i log con `docker-compose logs`

2. **Errore di connessione a Google Calendar:**
   - Verifica che il token OAuth2 sia valido
   - Controlla che le credenziali nel `.env` siano corrette
   - Verifica che l'API Google Calendar sia abilitata

3. **Email non vengono inviate:**
   - Verifica le credenziali SMTP
   - Controlla le impostazioni di sicurezza dell'account email

### Debugging

Per effettuare debugging, puoi accedere al container:

```bash
docker-compose exec chatbot bash
```

Oppure visualizzare i log in tempo reale:

```bash
docker-compose logs -f chatbot
```

## Scalabilità

Per ambienti con alto traffico, considera:

1. Utilizzo di un load balancer
2. Scaling orizzontale con più istanze del servizio
3. Utilizzo di Redis per la gestione delle sessioni
4. Implementazione di rate limiting
5. Utilizzo di un CDN per i file statici

## Monitoraggio delle prestazioni

Considera l'implementazione di:

1. Health check endpoint (`/health`)
2. Monitoraggio del tempo di risposta
3. Allarmi per errori frequenti
4. Profilazione delle API per identificare colli di bottiglia