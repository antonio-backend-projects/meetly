# Configurazione delle Variabili d'Ambiente

Questa guida descrive tutte le variabili d'ambiente necessarie per il corretto funzionamento del chatbot.

## File .env

Tutte le configurazioni dell'applicazione sono gestite tramite variabili d'ambiente. Per iniziare, copia il file `.env.example` in `.env`:

```bash
cp .env.example .env
```

Poi modifica il file `.env` con i tuoi valori specifici.

## Variabili d'Ambiente Obbligatorie

### OPENAI_API_KEY

**Descrizione**: Chiave API per accedere ai servizi OpenAI
**Formato**: `sk-...` (stringa alfanumerica che inizia con "sk-")
**Come ottenerla**: 
1. Vai su [OpenAI Platform](https://platform.openai.com/)
2. Accedi o crea un account
3. Vai su "API Keys"
4. Clicca su "Create new secret key"
5. Copia la chiave generata

**Esempio**:
```
OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz1234567890ABCDEFG
```

### CHATBOT_API_TOKEN

**Descrizione**: Token segreto per l'autenticazione delle API del chatbot
**Formato**: Stringa alfanumerica casuale
**Come generarla**: Crea una stringa casuale complessa (almeno 32 caratteri)

**Esempio**:
```
CHATBOT_API_TOKEN=5V9mA1rN6xFtKz3pQ8wB2uJcL7dE4oYh
```

## Variabili d'Ambiente per Google Calendar

### GOOGLE_CALENDAR_ID

**Descrizione**: Identificatore univoco del calendario Google da utilizzare
**Formato**: Indirizzo email o ID calendario
**Come ottenerlo**: 
1. Apri Google Calendar
2. Vai su "Impostazioni e condivisione" del calendario desiderato
3. Nella sezione "Integrazione calendario", trova "ID calendario"

**Esempi**:
```
GOOGLE_CALENDAR_ID=lantoniotrento@gmail.com
GOOGLE_CALENDAR_ID=abcd1234@group.calendar.google.com
```

### GOOGLE_CLIENT_ID

**Descrizione**: ID client OAuth2 per l'autenticazione con Google Calendar API
**Formato**: Stringa alfanumerica con suffisso `.apps.googleusercontent.com`
**Come ottenerla**: 
1. Vai su [Google Cloud Console](https://console.cloud.google.com/)
2. Seleziona il tuo progetto
3. Vai su "API e servizi" > "Credenziali"
4. Trova l'ID client OAuth2 e copia il valore

**Esempio**:
```
GOOGLE_CLIENT_ID=560931693694-6gdk91m56uv46245ceheljg16dvl7s5e.apps.googleusercontent.com
```

### GOOGLE_CLIENT_SECRET

**Descrizione**: Segreto client OAuth2 per l'autenticazione con Google Calendar API
**Formato**: Stringa alfanumerica che inizia con "GOCSPX-"
**Come ottenerla**: 
1. Vai su [Google Cloud Console](https://console.cloud.google.com/)
2. Seleziona il tuo progetto
3. Vai su "API e servizi" > "Credenziali"
4. Trova il segreto client OAuth2 e copia il valore

**Esempio**:
```
GOOGLE_CLIENT_SECRET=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
```

### GOOGLE_PROJECT_ID

**Descrizione**: ID del progetto Google Cloud
**Formato**: Stringa identificativa del progetto
**Come ottenerla**: 
1. Vai su [Google Cloud Console](https://console.cloud.google.com/)
2. Seleziona il tuo progetto
3. Nella barra superiore, trova l'ID del progetto

**Esempio**:
```
GOOGLE_PROJECT_ID=n8n-antoniotrento-gcalendar
```

## Variabili d'Ambiente per la Configurazione delle Fasce Orarie

### AVAILABLE_TIME_SLOTS

**Descrizione**: Fasce orarie disponibili per le prenotazioni di appuntamenti
**Formato**: `giorno:start-end,start-end;giorno:start-end`
**Giorni**: 0=Lunedì, 1=Martedì, ..., 6=Domenica
**Orari**: HH:MM-HH:MM (24 ore)

**Esempi**:
```
# Lunedì e Martedì: 09:00-11:00 e 14:00-16:00
AVAILABLE_TIME_SLOTS=0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00

# Lun-Ven: 09:00-12:00 e 14:00-18:00
AVAILABLE_TIME_SLOTS=0:09:00-12:00,14:00-18:00;1:09:00-12:00,14:00-18:00;2:09:00-12:00,14:00-18:00;3:09:00-12:00,14:00-18:00;4:09:00-12:00,14:00-18:00

# Lun-Ven: 09:00-18:00 (tutto il giorno)
AVAILABLE_TIME_SLOTS=0:09:00-18:00;1:09:00-18:00;2:09:00-18:00;3:09:00-18:00;4:09:00-18:00
```

### ADDITIONAL_INVITEE_EMAIL

**Descrizione**: Indirizzo email aggiuntivo da includere in tutti gli inviti alle riunioni
**Formato**: Indirizzo email valido
**Uso**: Opzionale - lasciare vuoto se non si desidera includere email aggiuntive

**Esempio**:
```
ADDITIONAL_INVITEE_EMAIL=nome.cognome@azienda.com
```

## Variabili d'Ambiente per l'Invio Email

### EMAIL_PROVIDER

**Descrizione**: Provider email da utilizzare per l'invio
**Valori possibili**: 
- `yahoo` (per Yahoo Mail)
- `gmail` (per Gmail)
- `sendgrid` (per SendGrid)
- `generic` (per configurazione SMTP generica)

**Esempio**:
```
EMAIL_PROVIDER=yahoo
```

### Configurazione per Yahoo Mail

```
SMTP_USERNAME=antonio.trento@yahoo.it
SMTP_PASSWORD=app_password_generata
EMAIL_SENDER=antonio.trento@yahoo.it
```

### Configurazione per Gmail

```
SMTP_USERNAME=antonio.trento@gmail.com
SMTP_PASSWORD=app_password_generata
EMAIL_SENDER=antonio.trento@gmail.com
```

### Configurazione SMTP generica

```
SMTP_SERVER=smtp.tuo-provider.com
SMTP_PORT=587
SMTP_USERNAME=tuo_indirizzo@email.com
SMTP_PASSWORD=la_tua_password
EMAIL_SENDER=tuo_indirizzo@email.com
```

### Configurazione per SendGrid

```
SENDGRID_API_KEY=SG.xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
EMAIL_SENDER=tuo_indirizzo@email.com
```

## Variabili d'Ambiente Opzionali

### PORT

**Descrizione**: Porta su cui l'applicazione ascolta le richieste
**Valore predefinito**: 8000
**Esempio**: 
```
PORT=8000
```

## Esempio completo di file .env

```
# Configurazione API
OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz1234567890ABCDEFG
CHATBOT_API_TOKEN=5V9mA1rN6xFtKz3pQ8wB2uJcL7dE4oYh

# Configurazione Google Calendar API (OAuth2)
GOOGLE_CALENDAR_ID=lantoniotrento@gmail.com
GOOGLE_CLIENT_ID=560931693694-6gdk91m56uv46245ceheljg16dvl7s5e.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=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
GOOGLE_PROJECT_ID=n8n-antoniotrento-gcalendar

# Configurazione fasce orarie disponibili (lunedi=0, domenica=6)
# Formato: giorno:start-end,start-end;giorno:start-end
# Esempio: 0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00
AVAILABLE_TIME_SLOTS=0:09:00-12:00,14:00-18:00;1:09:00-12:00,14:00-18:00;2:09:00-12:00,14:00-18:00;3:09:00-12:00,14:00-18:00;4:09:00-12:00,14:00-18:00

# Email aggiuntiva da includere negli inviti
ADDITIONAL_INVITEE_EMAIL=nome.cognome@azienda.com

# Configurazione Email
EMAIL_PROVIDER=yahoo
SMTP_USERNAME=antonio.trento@yahoo.it
SMTP_PASSWORD=app_password_generata
EMAIL_SENDER=antonio.trento@yahoo.it

# Porta dell'applicazione
PORT=8000
```

## Sicurezza

### Best Practices

1. **Non committare mai il file `.env`**: È già incluso nel `.gitignore`
2. **Usa password complesse**: Genera token e password casuali e complesse
3. **Limita i permessi**: Fornisci solo i permessi necessari per ogni servizio
4. **Ruota regolarmente le credenziali**: Cambia periodicamente le API key e le password
5. **Usa App Password per Yahoo/Gmail**: Non usare la password principale dell'account

### Protezione delle Credenziali

- Mantieni il file `.env` fuori dal controllo versione
- In produzione, usa segreti del gestore di deployment (Docker secrets, Kubernetes secrets, ecc.)
- Non esporre mai le credenziali nei log dell'applicazione
- Usa HTTPS in produzione per proteggere i token durante il transito

## Verifica della Configurazione

### Verifica delle variabili d'ambiente

Per verificare che le variabili siano configurate correttamente:

```bash
# Verifica le variabili nel container
docker-compose exec chatbot printenv | grep -E "(GOOGLE|OPENAI|CHATBOT|SMTP|EMAIL|AVAILABLE|ADDITIONAL)"

# Verifica la presenza del file .env
docker-compose exec chatbot ls -la .env
```

### Verifica del funzionamento

Per verificare che tutte le variabili siano configurate correttamente:

1. Avvia l'applicazione
2. Controlla i log per eventuali errori di configurazione
3. Prova gli endpoint di test
4. Verifica che il file di log `logs/chat.log` venga creato e scritto

Se l'applicazione si avvia senza errori, la configurazione è corretta.