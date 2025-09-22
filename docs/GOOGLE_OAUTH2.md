# Configurazione Google Calendar con OAuth2

Questa guida spiega come configurare Google Calendar per il chatbot utilizzando OAuth2 invece del Service Account.

## Perché OAuth2 invece del Service Account?

L'approccio con OAuth2 è stato adottato perché:
1. Permette la creazione automatica di link Google Meet univoci per ogni evento
2. Consente l'invio di inviti ai partecipanti agli eventi
3. Funziona meglio con account Google personali
4. È lo stesso approccio utilizzato da n8n con successo

## Passaggi per configurare OAuth2

### 1. Preparazione delle credenziali OAuth2

Le credenziali OAuth2 sono già presenti nel progetto:
- `GOOGLE_CLIENT_ID`: 560931693694-6gdk91m56uv46245ceheljg16dvl7s5e.apps.googleusercontent.com
- `GOOGLE_CLIENT_SECRET`: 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
- `GOOGLE_PROJECT_ID`: n8n-antoniotrento-gcalendar

Queste credenziali sono state fornite e sono già configurate nel file `.env`.

### 2. Esecuzione dell'autenticazione OAuth2 (con Docker)

Poiché l'applicazione gira in un container Docker, devi eseguire l'autenticazione dall'interno del container:

```bash
# Avvia i container
docker-compose up -d

# Esegui lo script di setup dall'interno del container
docker-compose exec chatbot python setup_oauth.py
```

### 3. Processo di autenticazione per ambiente WSL

Se stai usando WSL (Windows Subsystem for Linux) o un ambiente senza accesso al browser:

```bash
# Esegui in modalità senza browser
docker-compose exec chatbot python setup_oauth.py --no-browser
```

Quando usi l'opzione `--no-browser`:
1. Ti verrà mostrato un URL da aprire nel browser
2. Apri l'URL nel tuo browser Windows
3. Dopo l'autorizzazione, copia l'intero URL di reindirizzamento che appare nella barra dell'indirizzo
4. Incolla l'URL completo quando lo script te lo chiede

### 4. Verifica del funzionamento

Dopo l'autenticazione, puoi verificare che tutto funzioni correttamente:

```bash
# Controlla che il token sia stato generato
docker-compose exec chatbot ls -la credentials/token.json

# Verifica i log per errori
docker-compose logs chatbot
```

## Differenze rispetto al Service Account

### Vantaggi di OAuth2:
- Creazione automatica di link Google Meet univoci
- Possibilità di invitare partecipanti agli eventi
- Maggiore compatibilità con account personali
- Funzionalità complete di Google Calendar

### Limitazioni:
- Richiede un passo di autenticazione manuale iniziale
- Il token di accesso ha una scadenza (viene rinnovato automaticamente)
- L'applicazione agisce come se fosse l'utente, non come un servizio separato

## Gestione del token

Il token di accesso viene salvato in `credentials/token.json` e viene rinnovato automaticamente quando scade. Questo file è montato nel container Docker tramite volume, quindi è accessibile anche dall'host.

## Risoluzione dei problemi

### "Token non valido" o "Accesso negato"
1. Elimina il file `credentials/token.json`:
   ```bash
   rm credentials/token.json
   ```
2. Esegui nuovamente l'autenticazione:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```

### "Calendario non trovato"
1. Verifica che `GOOGLE_CALENDAR_ID` nel file `.env` sia corretto
2. Può essere l'indirizzo email del tuo account o "primary" per il calendario principale

### "Errore nell'autenticazione"
1. Verifica che le credenziali nel file `.env` siano corrette
2. Controlla che l'applicazione OAuth2 sia configurata correttamente in Google Cloud Console
3. Assicurati che gli URI di redirect siano configurati correttamente

### Problemi specifici con WSL
1. Usa sempre l'opzione `--no-browser`:
   ```bash
   docker-compose exec chatbot python setup_oauth.py --no-browser
   ```
2. Copia l'intero URL di reindirizzamento dopo l'autorizzazione

## Sicurezza

- Il file `credentials/token.json` contiene il token di accesso e non deve essere condiviso
- È già incluso nel `.gitignore` per evitare che venga committato
- Se sospetti che il token sia stato compromesso, rigeneralo eseguendo nuovamente lo script di autenticazione