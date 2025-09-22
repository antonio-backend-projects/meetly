# Documentazione per Sviluppatori

Questa guida descrive come configurare l'ambiente di sviluppo per il chatbot.

## Prerequisiti

- Python 3.11+
- pip (gestore di pacchetti Python)
- Ambiente virtuale (consigliato)

## Configurazione Iniziale

### 1. Clonare il Repository

```bash
git clone <url-del-repository>
cd chatbot-atrento.net
```

### 2. Creare un Ambiente Virtuale

```bash
python -m venv venv
```

Attivare l'ambiente virtuale:

Su Windows:
```bash
venv\Scripts\activate
```

Su macOS e Linux:
```bash
source venv/bin/activate
```

### 3. Installare le Dipendenze

```bash
pip install -r requirements.txt
```

### 4. Configurare le Variabili d'Ambiente

Creare il file `.env` basato su `.env.example`:

```bash
cp .env.example .env
```

Modificare il file `.env` con i valori appropriati:

```bash
nano .env
```

### 5. Configurazione di Google Calendar API

#### Autenticazione OAuth2

1. Seguire la guida in `docs/GOOGLE_OAUTH2_SETUP.md` per creare le credenziali OAuth2
2. Eseguire l'autenticazione:
   ```bash
   python setup_oauth.py
   ```
   oppure se si usa Docker:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```

### 6. Configurare OpenAI

1. Andare su [OpenAI Platform](https://platform.openai.com/)
2. Creare un account o accedere
3. Generare una API Key nella sezione "API Keys"
4. Copiare la chiave nel file `.env`

### 7. Configurare l'Invio Email

#### Per Yahoo:
1. Abilitare la verifica in due passaggi sull'account Yahoo
2. Generare una "App Password":
   - Andare su "Gestisci l'account"
   - Sicurezza > Verifica in due passaggi
   - Scorre fino a "App Password"
   - Generare una nuova App Password
   - Copiare la password generata
3. Inserire le credenziali nel file `.env`:
   - `SMTP_USERNAME`: L'indirizzo email Yahoo
   - `SMTP_PASSWORD`: La App Password generata
   - `EMAIL_SENDER`: L'indirizzo email Yahoo

## Avvio dell'Ambiente di Sviluppo

### Con Docker (consigliato per testing)

```bash
docker-compose up --build
```

### Senza Docker

```bash
python main.py
```

L'applicazione sarà disponibile all'indirizzo `http://localhost:8000`

## Testing

Per eseguire i test automatici:

```bash
pytest tests/ -v
```

## Struttura del Progetto

```
chatbot-atrento.net/
├── main.py                 # Entry point FastAPI
├── auth.py                 # Gestione autenticazione
├── chat.py                 # Logica chat con OpenAI
├── calendar_api.py         # Integrazione Google Calendar
├── mailer.py               # Invio email
├── schemas.py              # Modelli Pydantic
├── setup_oauth.py          # Script di autenticazione OAuth2
├── requirements.txt        # Dipendenze Python
├── .env.example            # Esempio di configurazione
├── Dockerfile              # Configurazione Docker
├── docker-compose.yml      # Configurazione Docker Compose
├── README.md               # Istruzioni generali
├── DEPLOY.md               # Guida al deploy
├── TESTING.md              # Guida ai test
├── .gitignore              # File ignorati da Git
├── docs/                   # Documentazione
│   ├── API.md              # Documentazione API
│   ├── PROMPT.md           # Prompt dell'assistente
│   ├── GOOGLE_OAUTH2.md    # Documentazione OAuth2
│   ├── GOOGLE_OAUTH2_SETUP.md # Guida alla configurazione OAuth2
│   ├── GOOGLE_CALENDAR_NOTIFICATIONS.md # Configurazione notifiche
│   ├── ENVIRONMENT.md      # Variabili d'ambiente
│   ├── TROUBLESHOOTING.md  # Risoluzione problemi
│   └── DEVELOPMENT.md      # Guida per sviluppatori
├── templates/              # Template HTML
│   └── index.html          # Pagina principale
├── static/                 # File statici
│   ├── style.css           # Stile del widget chat
│   └── chat.js             # Logica frontend
├── logs/                   # Directory per i log
├── credentials/            # Directory per le credenziali
│   ├── client_secret.json  # Credenziali OAuth2
│   └── token.json          # Token di accesso (generato)
└── tests/                  # Test automatici
    └── test_chatbot.py     # Test del chatbot
```

## Sviluppo delle Funzionalità

### Aggiungere una nuova API

1. Creare un nuovo file nel progetto (es. `nuova_api.py`)
2. Definire il router FastAPI:
   ```python
   from fastapi import APIRouter
   
   router = APIRouter(prefix="/nuova_api", tags=["nuova_api"])
   
   @router.get("/")
   async def nuova_funzionalita():
       return {"messaggio": "Nuova funzionalità"}
   ```
3. Registrare il router in `main.py`:
   ```python
   from nuova_api import router as nuova_api_router
   app.include_router(nuova_api_router, prefix="/api", dependencies=[Depends(verify_token)])
   ```

### Modificare il prompt dell'assistente

1. Modificare la variabile `SYSTEM_PROMPT` in `chat.py`
2. Aggiornare la documentazione in `docs/PROMPT.md`

### Aggiungere un nuovo modello dati

1. Aggiungere il modello in `schemas.py`:
   ```python
   class NuovoModello(BaseModel):
       campo1: str
       campo2: int
   ```
2. Importare il modello nei file che lo utilizzano

## Debugging

### Modalità di debug

Per abilitare il debug durante lo sviluppo, avviare l'applicazione con:

```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --reload --log-level debug
```

### Accesso al container Docker

```bash
docker-compose exec chatbot bash
```

### Visualizzazione dei log in tempo reale

```bash
docker-compose logs -f chatbot
```

## Best Practices per lo Sviluppo

1. **Usare sempre l'ambiente virtuale** per isolare le dipendenze
2. **Non committare file sensibili** come il file delle credenziali o il file `.env`
3. **Aggiornare requirements.txt** quando si aggiungono nuove dipendenze:
   ```bash
   pip freeze > requirements.txt
   ```
4. **Scrivere test** per le nuove funzionalità
5. **Seguire il principio DRY** (Don't Repeat Yourself) e mantenere il codice modulare
6. **Documentare le modifiche** al codice e alle API
7. **Usare tipizzazione** per migliorare la qualità del codice
8. **Seguire lo stile PEP 8** per il codice Python

## Gestione delle Versioni

### Aggiornamento delle dipendenze

Per aggiornare le dipendenze Python:

1. Aggiornare il file `requirements.txt`:
   ```bash
   pip install --upgrade -r requirements.txt
   pip freeze > requirements.txt
   ```

2. Ricostruire l'immagine Docker:
   ```bash
   docker-compose build --no-cache
   ```

### Versioning semantico

Seguire il versioning semantico per le release:
- MAJOR versione quando si introducono modifiche incompatibili
- MINOR versione quando si aggiungono funzionalità retrocompatibili
- PATCH versione quando si correggono bug retrocompatibili

## Deployment per lo sviluppo

### Variabili d'ambiente per sviluppo

Creare un file `.env.dev` per l'ambiente di sviluppo:

```bash
cp .env.example .env.dev
```

### Avvio in modalità sviluppo

```bash
docker-compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

## Risoluzione dei Problemi Comuni

### Errore: "ModuleNotFoundError"

Se si verifica un errore di modulo non trovato:

1. Verificare che l'ambiente virtuale sia attivo
2. Reinstallare le dipendenze:
   ```bash
   pip install -r requirements.txt
   ```

### Errore: "No such file or directory: 'credentials/token.json'"

1. Eseguire l'autenticazione OAuth2:
   ```bash
   python setup_oauth.py
   ```

### Errore: "Invalid API Key"

1. Verificare che la chiave API di OpenAI nel file `.env` sia corretta
2. Verificare che la chiave non sia scaduta

### Errore: "SMTP authentication failed"

1. Verificare che le credenziali SMTP nel file `.env` siano corrette
2. Se si usa Yahoo, assicurarsi di utilizzare una App Password e non la password normale

## Contribuzione

### Processo di contribuzione

1. Creare un branch per la feature:
   ```bash
   git checkout -b feature/nome-feature
   ```

2. Fare le modifiche necessarie

3. Scrivere test per la nuova funzionalità

4. Aggiornare la documentazione

5. Creare un commit con un messaggio descrittivo:
   ```bash
   git commit -m "Aggiungi: descrizione della feature"
   ```

6. Fare push del branch:
   ```bash
   git push origin feature/nome-feature
   ```

7. Creare una Pull Request su GitHub

### Code Review

Tutte le modifiche devono passare attraverso una code review prima di essere mergiate nel branch principale.