# Creazione dell'Autenticazione OAuth2 in Google Cloud Console

Questa guida spiega passo dopo passo come configurare l'autenticazione OAuth2 per l'accesso alle Google Calendar API.

## Prerequisiti

- Un account Google (personale o business)
- Accesso a [Google Cloud Console](https://console.cloud.google.com/)

## Passaggi per la configurazione

### 1. Creare un progetto Google Cloud

1. Accedi alla [Google Cloud Console](https://console.cloud.google.com/)
2. Se hai già un progetto, selezionalo dal menu a discesa in alto
3. Se non hai un progetto o vuoi crearne uno nuovo:
   - Clicca su "Seleziona un progetto" (in alto a sinistra)
   - Clicca su "Nuovo progetto"
   - Inserisci un nome per il progetto (ad esempio "chatbot-calendar")
   - Clicca su "Crea"

### 2. Abilitare le Google Calendar API

1. Nella barra di navigazione a sinistra, clicca su "API e servizi" > "Libreria"
2. Nella barra di ricerca, digita "Google Calendar API"
3. Clicca sul risultato "Google Calendar API"
4. Clicca su "Abilita"

### 3. Configurare le credenziali OAuth2

1. Nella barra di navigazione a sinistra, clicca su "API e servizi" > "Credenziali"
2. Clicca su "Crea credenziali" > "ID client OAuth"
3. Se ti viene chiesto di configurare il consenso OAuth, clicca su "Configura schermata di consenso"
4. Seleziona "Esterno" e clicca su "Crea"
5. Compila i campi richiesti:
   - **Nome dell'app**: Chatbot Calendar
   - **Indirizzo email di supporto**: Il tuo indirizzo email
   - **Indirizzo email dell'amministratore**: Il tuo indirizzo email
6. Clicca su "Salva e continua"
7. Nella sezione "Ambiti", clicca su "Aggiungi o rimuovi ambiti"
8. Cerca e seleziona l'ambito `https://www.googleapis.com/auth/calendar`
9. Clicca su "Aggiorna"
10. Clicca su "Salva e continua" per le sezioni successive
11. Nella sezione "Utenti di test", aggiungi il tuo indirizzo email
12. Clicca su "Salva e continua" e poi su "Torna alla dashboard"

### 4. Creare l'ID client OAuth 2.0

1. Torna alla sezione "Credenziali"
2. Clicca su "Crea credenziali" > "ID client OAuth"
3. Seleziona "Applicazione desktop" come tipo di applicazione
4. Inserisci un nome (ad esempio "Chatbot Desktop App")
5. **Configurazione importante degli URI di redirect**:
   Nella sezione "URI di redirect autorizzati", aggiungi questi URI essenziali:
   - `http://localhost`
   - `http://localhost:8080`
   - `http://127.0.0.1:8080`
6. Clicca su "Crea"
7. Verranno mostrati il tuo **ID client** e il **Segreto client**
8. Copia questi valori, ti serviranno per configurare l'applicazione

### 5. Configurare il file `.env`

1. Apri il file `.env` nella root del progetto
2. Aggiorna le seguenti variabili con i valori ottenuti:
   ```
   GOOGLE_CLIENT_ID=il_tuo_id_client
   GOOGLE_CLIENT_SECRET=il_tuo_segreto_client
   GOOGLE_PROJECT_ID=il_nome_del_tuo_progetto
   ```

### 6. Eseguire l'autenticazione OAuth2 (con Docker)

Poiché l'applicazione gira in un container Docker, devi eseguire l'autenticazione dall'interno del container:

```bash
# Avvia i container
docker-compose up -d

# Esegui lo script di setup dall'interno del container
docker-compose exec chatbot python setup_oauth.py
```

Se stai eseguendo su un server remoto o in ambiente WSL senza accesso al browser:

```bash
# Esegui in modalità senza browser
docker-compose exec chatbot python setup_oauth.py --no-browser
```

### 7. Seguire le istruzioni dell'autenticazione

1. Si aprirà una finestra del browser (o ti verrà mostrato un URL)
2. Accedi con il tuo account Google
3. Google ti chiederà di autorizzare l'accesso al calendario
4. Conferma le autorizzazioni
5. Lo script salverà il token di accesso in `credentials/token.json`

## Configurazione del redirect URI

**Importante**: Per evitare errori di "redirect_uri mancante", assicurati di aver configurato correttamente gli URI di redirect come descritto nel passaggio 4. Gli URI essenziali sono:
- `http://localhost`
- `http://localhost:8080`
- `http://127.0.0.1:8080`

## Risoluzione dei problemi di autenticazione

### "Accesso bloccato: errore di autorizzazione" o "Missing required parameter: redirect_uri"

1. Verifica che gli URI di redirect siano configurati correttamente nel Google Cloud Console
2. Assicurati di aver aggiunto tutti e tre gli URI essenziali:
   - `http://localhost`
   - `http://localhost:8080`
   - `http://127.0.0.1:8080`
3. Se stai usando l'opzione `--no-browser`, copia l'intero URL di reindirizzamento dopo l'autorizzazione

### "could not locate runnable browser" (ambiente WSL)

1. Usa sempre l'opzione `--no-browser` in ambienti WSL:
   ```bash
   docker-compose exec chatbot python setup_oauth.py --no-browser
   ```

### Modalità manuale per ambiente WSL

Quando usi l'opzione `--no-browser` in ambiente WSL:

1. Ti verrà mostrato un URL da aprire nel browser
2. Apri l'URL nel tuo browser Windows
3. Dopo l'autorizzazione, copia l'intero URL di reindirizzamento che appare nella barra dell'indirizzo
4. Incolla l'URL completo quando lo script te lo chiede

## Verifica del funzionamento

Dopo aver completato la configurazione:

1. Avvia l'applicazione:
   ```bash
   docker-compose up
   ```

2. Verifica che non ci siano errori nei log:
   ```bash
   docker-compose logs chatbot
   ```

3. Prova a richiedere gli slot disponibili:
   ```bash
   curl -X POST "http://localhost:8000/api/calendar/available_slots" \
     -H "Authorization: Bearer IL_TUO_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{
       "user_id": "test_user",
       "start_date": "2025-09-21",
       "end_date": "2025-09-28"
     }'
   ```

## Risoluzione dei problemi

### "Redirect URI mismatch"

1. Verifica che gli URI di redirect siano configurati correttamente nei parametri OAuth2
2. Aggiungi `http://localhost` e `http://127.0.0.1:8080` come URI di redirect autorizzati

### "Accesso negato" o "Autorizzazione negata"

1. Verifica che l'utente di test sia stato aggiunto nella schermata di consenso OAuth
2. Assicurati di accedere con l'account corretto durante l'autenticazione

### "API Calendar non abilitata"

1. Verifica che la Google Calendar API sia stata abilitata nel progetto
2. Controlla che l'API key sia associata al progetto corretto

## Sicurezza

- Non condividere pubblicamente l'ID client e il segreto client
- Aggiungi il file `credentials/client_secret.json` al `.gitignore`
- Se sospetti che le credenziali siano state compromesse, rigenerale nella Google Cloud Console
- Limita gli ambiti alle sole API necessarie (in questo caso solo Google Calendar)