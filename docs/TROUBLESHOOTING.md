# Troubleshooting del Chatbot

Questa guida aiuta a identificare e risolvere i problemi comuni che possono verificarsi durante l'utilizzo del chatbot.

## Errori Comuni e Soluzioni

### 1. Errore: "No such file or directory: 'credentials/token.json'"

**Causa**: Il token OAuth2 non è stato generato.

**Soluzione**:
1. Esegui lo script di autenticazione OAuth2 dal container:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```
2. Segui le istruzioni nel browser per autorizzare l'accesso
3. Verifica che il file `credentials/token.json` sia stato creato:
   ```bash
   docker-compose exec chatbot ls -la credentials/token.json
   ```

### 2. Errore: "Invalid token" o "Token expired"

**Causa**: Il token OAuth2 è scaduto o non è più valido.

**Soluzione**:
1. Elimina il token esistente:
   ```bash
   rm credentials/token.json
   ```
2. Esegui nuovamente l'autenticazione:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```

### 3. Errore: "404 Not Found" durante la creazione dell'appuntamento

**Causa**: Il `GOOGLE_CALENDAR_ID` specificato non è corretto.

**Soluzione**:
1. Verifica l'ID del calendario nel file `.env`:
   ```bash
   cat .env | grep GOOGLE_CALENDAR_ID
   ```
2. Usa "primary" per il calendario principale o l'indirizzo email completo del calendario specifico.

### 4. Errore: "Invalid API Key" per OpenAI

**Causa**: La chiave API di OpenAI non è valida o è scaduta.

**Soluzione**:
1. Verifica la chiave nel file `.env`:
   ```bash
   cat .env | grep OPENAI_API_KEY
   ```
2. Genera una nuova chiave API su [OpenAI Platform](https://platform.openai.com/)
3. Aggiorna la variabile nel file `.env` con la nuova chiave

### 5. Errore: "SMTP authentication failed"

**Causa**: Credenziali email non valide o configurazione SMTP errata.

**Soluzione**:
1. Verifica le credenziali nel file `.env`:
   ```bash
   cat .env | grep -E "(SMTP|EMAIL)"
   ```
2. Se usi Yahoo, assicurati di:
   - Avere abilitato la verifica in due passaggi
   - Generato un'App Password (non usare la password normale)
   - Inserito correttamente l'App Password nel file `.env`

### 6. Errore: "Token non valido" nelle richieste API

**Causa**: Il token Bearer fornito nelle richieste non corrisponde a `CHATBOT_API_TOKEN` nel file `.env`.

**Soluzione**:
1. Verifica il token nel file `.env`:
   ```bash
   cat .env | grep CHATBOT_API_TOKEN
   ```
2. Assicurati di usare lo stesso token nelle richieste API:
   ```bash
   curl -X POST "http://localhost:8000/api/chat/" \
     -H "Authorization: Bearer IL_TUO_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"message": "Ciao", "user_id": "test_user"}'
   ```

## Debug Avanzato

### Visualizzazione dei log

Per ottenere informazioni dettagliate sugli errori:

```bash
# Visualizza i log dell'applicazione
tail -f logs/chat.log

# Visualizza i log dei container Docker
docker-compose logs -f

# Visualizza i log di un container specifico
docker-compose logs -f chatbot
```

### Accesso al container

Per eseguire debug all'interno del container:

```bash
# Accedi al container del chatbot
docker-compose exec chatbot bash

# Dentro il container, puoi:
# - Verificare le variabili d'ambiente
printenv | grep -E "(GOOGLE|OPENAI|CHATBOT)"

# - Verificare la presenza dei file
ls -la credentials/
```

### Test delle API

Per testare le API direttamente:

```bash
# Test di salute
curl -X GET "http://localhost:8000/health"

# Test della chat
curl -X POST "http://localhost:8000/api/chat/" \
  -H "Authorization: Bearer IL_TUO_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message": "Ciao", "user_id": "test_user"}'

# Test degli slot disponibili
curl -X POST "http://localhost:8000/api/calendar/available_slots" \
  -H "Authorization: Bearer IL_TUO_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "test_user",
    "start_date": "2025-09-21",
    "end_date": "2025-09-28"
  }'
```

## Problemi con Docker

### Container che non si avviano

Se i container non si avviano correttamente:

1. Verifica i log:
   ```bash
   docker-compose logs
   ```

2. Ricostruisci le immagini:
   ```bash
   docker-compose down
   docker-compose up --build
   ```

3. Verifica che le porte non siano occupate:
   ```bash
   netstat -tuln | grep 8000
   ```

### Problemi di rete

Se l'applicazione non è accessibile:

1. Verifica che i container siano in esecuzione:
   ```bash
   docker-compose ps
   ```

2. Verifica la connettività tra container:
   ```bash
   docker-compose exec chatbot ping redis
   ```

## Verifica della Configurazione OAuth2

### Checklist per Google Calendar OAuth2

Prima di segnalare un problema con Google Calendar, verifica:

- [ ] Il file `credentials/client_secret.json` è presente
- [ ] Il file `credentials/token.json` è stato generato eseguendo `docker-compose exec chatbot python setup_oauth.py`
- [ ] L'utente ha autorizzato l'accesso al calendario durante il processo OAuth2
- [ ] Il `GOOGLE_CALENDAR_ID` nel file `.env` è corretto
- [ ] Le API Google Calendar sono abilitate nel progetto Google Cloud

### Rigenerazione del token OAuth2

Se hai problemi persistenti con Google Calendar:

1. Elimina il token esistente:
   ```bash
   rm credentials/token.json
   ```

2. Esegui nuovamente l'autenticazione:
   ```bash
   docker-compose exec chatbot python setup_oauth.py
   ```

3. Segui le istruzioni nel browser

## Verifica della Configurazione

### Checklist di controllo generale

Prima di segnalare un problema, verifica:

- [ ] Il file `.env` è configurato correttamente
- [ ] Il token OAuth2 è stato generato (`credentials/token.json`)
- [ ] La chiave API OpenAI è valida
- [ ] Le credenziali SMTP sono corrette
- [ ] I token di autenticazione sono validi
- [ ] Le porte necessarie sono disponibili
- [ ] I container Docker sono in esecuzione

Seguendo questi passaggi, dovresti essere in grado di identificare e risolvere la maggior parte dei problemi comuni con il chatbot.