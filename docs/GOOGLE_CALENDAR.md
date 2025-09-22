# Configurazione Google Calendar con Service Account

Questa guida spiega come configurare Google Calendar per il chatbot utilizzando un Service Account.

## Cos'è un Service Account?

Un Service Account è un tipo speciale di account Google che appartiene alla tua applicazione invece che a un singolo utente. È ideale per applicazioni server-to-server come il nostro chatbot perché:

- Non richiede interazione dell'utente per l'autenticazione
- Può accedere alle API Google in modo autonomo
- È più sicuro per applicazioni automatiche
- Permette accesso continuo senza necessità di refresh token

## Passaggi per creare un Service Account

### 1. Accedere alla Google Cloud Console

1. Vai su [Google Cloud Console](https://console.cloud.google.com/)
2. Seleziona il progetto "n8n-antoniotrento-gcalendar" o creane uno nuovo

### 2. Creare il Service Account

1. Nel menu di navigazione, vai su "IAM e Amministrazione" > "Service Account"
2. Clicca su "Crea Service Account"
3. Compila i campi richiesti:
   - **Nome account di servizio**: Ad esempio "chatbot-calendar"
   - **ID account di servizio**: Verrà generato automaticamente
   - **Descrizione account di servizio**: Ad esempio "Service Account per chatbot calendario"
4. Clicca su "Crea e continua"

### 3. Impostare i permessi

1. Nella sezione "Concedi questo account di servizio a progetti o account", puoi saltare questo passaggio
2. Clicca su "Continua"

### 4. Fornire accesso all'utente (opzionale)

1. Puoi saltare anche questo passaggio
2. Clicca su "Fatto"

### 5. Creare la chiave privata

1. Nella lista degli account di servizio, clicca sul nome dell'account appena creato
2. Vai alla scheda "Chiavi"
3. Clicca su "Aggiungi chiave" > "Crea nuova chiave"
4. Seleziona "JSON" come tipo di chiave
5. Clicca su "Crea"
6. Il file delle credenziali verrà scaricato automaticamente

### 6. Rinominare e posizionare il file

1. Rinomina il file scaricato in `google-service-account.json`
2. Posizionalo nella directory `credentials/` del progetto

## Configurazione delle variabili d'ambiente

Nel file `.env`, dovrai configurare due variabili relative a Google Calendar:

### GOOGLE_SERVICE_ACCOUNT_FILE

Questa variabile specifica il percorso del file delle credenziali del Service Account:

```
GOOGLE_SERVICE_ACCOUNT_FILE=credentials/google-service-account.json
```

Il percorso è relativo alla root del progetto.

### GOOGLE_CALENDAR_ID

Il `GOOGLE_CALENDAR_ID` è l'identificatore univoco del calendario Google che il chatbot utilizzerà per creare e gestire gli appuntamenti.

#### Come trovare il GOOGLE_CALENDAR_ID:

1. Apri Google Calendar nel browser
2. Nella barra laterale sinistra, individua il calendario che vuoi usare
3. Clicca sui tre puntini verticali accanto al nome del calendario
4. Seleziona "Impostazioni e condivisione"
5. Scorri fino alla sezione "Integrazione calendario"
6. Copia il valore sotto "ID calendario"

L'ID ha solitamente uno di questi formati:
- Una stringa alfanumerica lunga (es. `abcd1234@group.calendar.google.com`)
- Il tuo indirizzo email (per il calendario principale)

#### Esempi:

Per il calendario principale:
```
GOOGLE_CALENDAR_ID=tuoindirizzo@gmail.com
```

Per un calendario secondario:
```
GOOGLE_CALENDAR_ID=abcd1234@group.calendar.google.com
```

## Condividere il calendario con il Service Account

Per permettere al Service Account di accedere al calendario:

1. Nella pagina "Impostazioni e condivisione" del calendario
2. Vai alla sezione "Condividi con utenti specifici"
3. Clicca su "Aggiungi utenti"
4. Inserisci l'indirizzo email del Service Account (lo trovi nel file `google-service-account.json` sotto la chiave `client_email`)
5. Imposta i permessi su "Modifica informazioni e condivisione"
6. Clicca su "Invia"

## Abilitare le Google Calendar API

Assicurati che le Google Calendar API siano abilitate per il tuo progetto:

1. Nella Google Cloud Console, vai su "API e servizi" > "Libreria"
2. Cerca "Google Calendar API"
3. Clicca sul risultato e poi su "Abilita"

## Test della configurazione

Dopo aver completato tutti i passaggi, puoi testare la configurazione eseguendo l'applicazione e provando a richiedere gli slot disponibili o a creare un appuntamento.

Se tutto è configurato correttamente, il chatbot potrà:
- Leggere gli eventi esistenti nel calendario
- Creare nuovi eventi con link Google Meet
- Verificare la disponibilità oraria

## Risoluzione dei problemi

Se incontri problemi:

1. **"Insufficient Permission"**: Verifica che il calendario sia condiviso con il Service Account
2. **"File not found"**: Verifica che il file `google-service-account.json` sia nella posizione corretta
3. **"Calendar not found"**: Verifica che il `GOOGLE_CALENDAR_ID` sia corretto
4. **"API not enabled"**: Verifica che le Google Calendar API siano abilitate nel progetto

## Sicurezza

- Non condividere pubblicamente il file `google-service-account.json`
- Aggiungi il file al `.gitignore` per evitare che venga committato
- Se sospetti che le credenziali siano state compromesse, rigenera la chiave nel Google Cloud Console