# Istruzioni per l'installazione e l'avvio del progetto

## Prerequisiti

- Python 3.11+
- Docker e Docker Compose (opzionale, ma consigliato)
- Account Google con accesso a Google Calendar API
- Account OpenAI con accesso alle API
- Account email con accesso SMTP (ad esempio Yahoo, Gmail)

## Installazione

1. **Clona il repository:**
   ```bash
   git clone <url-del-repository>
   cd chatbot-atrento.net
   ```

2. **Crea un ambiente virtuale (opzionale ma consigliato):**
   ```bash
   python -m venv venv
   source venv/bin/activate  # Su Windows: venv\Scripts\activate
   ```

3. **Installa le dipendenze:**
   ```bash
   pip install -r requirements.txt
   ```

## Configurazione

### File di esempio

Il progetto include file di esempio per i file che vengono ignorati da Git per motivi di sicurezza:

- `.env.example` - File di esempio per le variabili d'ambiente
- `credentials/client_secret.json.example` - File di esempio per le credenziali OAuth2
- `credentials/token.json.example` - File di esempio per il token OAuth2

### 1. Configurazione delle variabili d'ambiente

1. **Copia il file `.env.example` in `.env`:**
   ```bash
   cp .env.example .env
   ```

2. **Modifica il file `.env` con i tuoi valori reali:**
   - `OPENAI_API_KEY`: La tua chiave API di OpenAI
   - `CHATBOT_API_TOKEN`: Un token segreto per l'autenticazione delle API
   - `GOOGLE_CALENDAR_ID`: L'ID del calendario Google da utilizzare
   - `AVAILABLE_TIME_SLOTS`: Fasce orarie disponibili per le prenotazioni
   - `ADDITIONAL_INVITEE_EMAIL`: Email aggiuntiva da includere negli inviti
   - Configurazione email (SMTP, ecc.)

### 2. Configurazione Google Calendar API con OAuth2

1. **Copia i file di esempio delle credenziali:**
   ```bash
   cp credentials/client_secret.json.example credentials/client_secret.json
   cp credentials/token.json.example credentials/token.json
   ```

2. **Configura Google Calendar API:**
   - Vai alla [Google Cloud Console](https://console.cloud.google.com/)
   - Crea un nuovo progetto o seleziona un progetto esistente
   - Abilita l'API Google Calendar
   - Crea credenziali OAuth2
   - Sostituisci i valori nel file `credentials/client_secret.json` con le tue credenziali reali

3. **Esegui l'autenticazione OAuth2:**
   ```bash
   python setup_oauth.py
   ```
   Segui le istruzioni nel browser per autorizzare l'accesso al tuo calendario.

### 3. Configurazione OpenAI

1. Vai a [OpenAI Platform](https://platform.openai.com/)
2. Crea un account e ottieni la tua API key
3. Inseriscila nel file `.env`

### 4. Configurazione dell'invio email

1. Se usi Yahoo, genera una "App Password" nelle impostazioni di sicurezza dell'account Yahoo
2. Inserisci le credenziali nel file `.env`

## Configurazione delle fasce orarie disponibili

Le fasce orarie disponibili per le prenotazioni sono configurate nel file `.env` con la variabile `AVAILABLE_TIME_SLOTS`:

**Formato:**
```
giorno:start-end,start-end;giorno:start-end
```

Dove:
- `giorno`: 0=Lunedì, 1=Martedì, ..., 6=Domenica
- `start-end`: Orario di inizio e fine in formato HH:MM-HH:MM
- Possono essere specificate più fasce orarie per lo stesso giorno separate da virgola
- Possono essere specificati più giorni separati da punto e virgola

**Esempi:**
```
# Lunedì e Martedì: 09:00-11:00 e 14:00-16:00
AVAILABLE_TIME_SLOTS=0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00

# Lun-Ven: 09:00-12:00 e 14:00-18:00
AVAILABLE_TIME_SLOTS=0:09:00-12:00,14:00-18:00;1:09:00-12:00,14:00-18:00;2:09:00-12:00,14:00-18:00;3:09:00-12:00,14:00-18:00;4:09:00-12:00,14:00-18:00

# Lun-Ven: 09:00-18:00 (tutto il giorno)
AVAILABLE_TIME_SLOTS=0:09:00-18:00;1:09:00-18:00;2:09:00-18:00;3:09:00-18:00;4:09:00-18:00
```

## Configurazione email aggiuntiva negli inviti

Puoi configurare un'email aggiuntiva da includere in tutti gli inviti alle riunioni:

```
ADDITIONAL_INVITEE_EMAIL=nome.cognome@azienda.com
```

## Avvio dell'applicazione

### Con Docker (consigliato)

```bash
docker-compose up --build
```

L'applicazione sarà accessibile all'indirizzo `http://localhost:8000`

### Senza Docker

```bash
python main.py
```

L'applicazione sarà accessibile all'indirizzo `http://localhost:8000`

## Integrazione nel sito web

Per integrare il widget chat nel tuo sito web, includi i seguenti tag nel tuo HTML:

```html
<link rel="stylesheet" href="http://localhost:8000/static/style.css">
<script src="http://localhost:8000/static/chat.js"></script>
```

E posiziona il seguente div nel punto in cui vuoi che appaia il pulsante della chat:

```html
<div id="chat-container"></div>
```

## Endpoint API

- `POST /api/chat/` - Invia un messaggio alla chat
- `POST /api/chat/confirm_appointment` - Conferma un appuntamento
- `POST /api/calendar/available_slots` - Ottiene gli slot disponibili per le prenotazioni
- `POST /api/calendar/check_availability` - Verifica la disponibilità di uno slot specifico
- `POST /api/calendar/suggest_slots` - Suggerisce slot alternativi

Tutti gli endpoint richiedono l'header `Authorization: Bearer <token>` dove `<token>` è il valore della variabile `CHATBOT_API_TOKEN` nel file `.env`.

## Logging

I log delle conversazioni sono salvati nel file `logs/chat.log`.

## File ignorati da Git

Il progetto utilizza un file `.gitignore` per escludere file sensibili e temporanei dal controllo versione. Per ulteriori informazioni, consulta `docs/GITIGNORE.md`.

## Documentazione aggiuntiva

- `docs/API.md` - Documentazione completa delle API
- `docs/GOOGLE_OAUTH2_SETUP.md` - Guida dettagliata per configurare OAuth2 con Google
- `docs/GOOGLE_OAUTH2.md` - Informazioni sull'uso di OAuth2 nel progetto
- `docs/TROUBLESHOOTING.md` - Guida per la risoluzione dei problemi
- `docs/ENVIRONMENT.md` - Descrizione dettagliata di tutte le variabili d'ambiente
- `docs/GITIGNORE.md` - Informazioni sui file ignorati da Git