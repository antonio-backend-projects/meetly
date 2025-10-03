Ottimo progetto! Ti lascio una review super mirata con fix pronti all’uso e note operative.

# Problemi critici (da sistemare subito)

1. **Endpoint duplicati `/chat`**

* In `chat.py` hai **3 definizioni** di `@router.post("/")`. In FastAPI l’ultima sovrascrive le precedenti → comportamento imprevedibile.
* **Fix**: tienine **una sola** (quella con la nuova logica “alternative vicine” è la migliore) ed elimina le altre due copie.

2. **Slot giornalieri: considera solo la prima fascia**

* In `calendar_api.get_available_slots_for_day()` generi gli slot **solo sulla prima fascia** del giorno (`first_slot`). Se hai mattina + pomeriggio, perdi metà disponibilità.
* **Fix (patch)**: iterare su **tutte** le fasce del giorno:

```python
# Sostituisci il blocco "Intervallo lavorativo" + ciclo mentre con questo:

available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)
day_of_week = target_date_local.weekday()

if available_slots_config and day_of_week not in available_slots_config:
    return []

day_windows = available_slots_config.get(day_of_week, [(9,0,18,0)])

available_slots: List[AppointmentSlot] = []
slot_duration = 30  # minuti

for (work_start_hour, work_start_minute, work_end_hour, work_end_minute) in day_windows:
    slot_time = target_date_local.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
    end_time  = target_date_local.replace(hour=work_end_hour,   minute=work_end_minute,   second=0, microsecond=0)

    while slot_time < end_time:
        if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute):
            if slot_time >= datetime.now(local_tz()):
                slot_end_time = slot_time + timedelta(minutes=slot_duration)
                if not _is_busy(service, slot_time, slot_end_time):
                    available_slots.append(AppointmentSlot(
                        start_time=to_rfc3339_z(slot_time),
                        end_time=to_rfc3339_z(slot_end_time)
                    ))
        slot_time += timedelta(minutes=slot_duration)

return available_slots
```

3. **Token API esposto nel front-end**

* In `static/chat.js` hai `CHATBOT_API_TOKEN` hardcoded → chiunque lo vede via DevTools.
* **Fix rapidi** (scegline uno):

  * **Cookie HttpOnly**: fai settare da backend un cookie `Authorization` (o sessione) e **rimuovi** il bearer dal JS.
  * **Reverse proxy** (Nginx) che aggiunge l’header `Authorization` lato server.
  * **CSRF + sessione** se vuoi essere rigoroso.

4. **OpenAI: modello deprecato**

* Usi `gpt-3.5-turbo` (EOL). Passa ad es. a `gpt-4o-mini` o al modello che stai usando oggi in produzione, e adegua la chiamata se stai su SDK nuovo.

  ```python
  response = openai_client.chat.completions.create(
      model="gpt-4o-mini",
      messages=messages,
      temperature=0.7,
      max_tokens=500
  )
  ```

5. **Log su file: assicurati esista la cartella**

* `logging.basicConfig(filename='logs/chat.log', ...)` → se `logs/` non esiste, crash.
* **Fix** in testa a `chat.py`:

  ```python
  os.makedirs("logs", exist_ok=True)
  ```

6. **Stato conversazione in memoria**

* `conversation_state` è in-RAM → con più worker/container perdi stato. Hai già **Redis** in compose: sfruttalo.
* **Approccio**: salva `conversation_state[user_id]` come JSON in Redis (TTL tipo 2h). (Posso fornirti snippet Redis se vuoi.)

# Migliorie importanti

* **OAuth in container**
  `authenticate_oauth2()`/`setup_oauth.py`: su container headless usa già `--no-browser` (ottimo). Assicurati che `credentials/` sia montata (lo è nel compose). Suggerisco di **non esporre** l’endpoint `/calendar/authenticate` in ambienti pubblici o di proteggerlo fortemente.

* **Google Meet link**
  Invece di patch dopo l’insert, puoi creare il Meet **in inserimento**:

  ```python
  event = {
      # ... summary/start/end ...
      "conferenceData": {
          "createRequest": {
              "requestId": f"meet-{datetime.now().timestamp()}",
              "conferenceSolutionKey": {"type": "hangoutsMeet"}
          }
      }
  }
  event = service.events().insert(calendarId=CALENDAR_ID, body=event, conferenceDataVersion=1, sendUpdates='all').execute()
  meeting_link = event.get("hangoutLink")
  ```

  Meno round-trip e più consistente.

* **Coerenza email**
  Le email dicono “aprendo il link creerai una nuova riunione” ma tu **crei già il Meet**. Aggiorna il testo per dire che il link è già pronto.

* **API `safe_*` semplificabili**
  `safe_check_availability`/`safe_create_appointment` passano argomenti (`start_rfc3339`, `start`) che le funzioni non accettano e poi degradano. O:

  * Semplifichi chiamando direttamente `check_availability(date, time)`/`create_appointment(name, email, date, time)`,
  * Oppure estendi le funzioni in `calendar_api` ad accettare opzionale `start_rfc3339/end_rfc3339`.

* **CORS e sicurezza**
  Se il widget è su un altro dominio, abilita CORS su FastAPI in modo mirato (origini consentite) e *non* usare token hardcoded.

* **Gestione orari inclusivi**
  `is_time_in_available_slots` è ok, ma attenzione agli edge (slot che inizia esattamente alla fine fascia). Il `while slot_time < end_time` già esclude quell’inizio, quindi ok.

* **`/calendar/available_slots` vuoto**
  Implementalo usando `get_available_slots_for_day` su un range `start_date..end_date` e ritorna i migliori N (perfeziona UX del frontend).

# Esempi di patch pronti

## A) Rimuovere duplicati `@router.post("/")` in `chat.py`

* **Mantieni solo la prima definizione** (quella con “NUOVA LOGICA: slot occupato -> suggerimenti vicini” e `handle_alternative_selection`).
* Elimina le due copie successive che ridefiniscono la stessa rotta.

## B) Aggiornare front-end per non esporre il token

* Rimuovi in `static/chat.js`:

  ```js
  const CHATBOT_API_TOKEN = 'token_segreto_per_autenticazione';
  ```
* E negli header fetch, rimuovi l’Authorization oppure leggi un cookie HttpOnly lato server (meglio soluzione server-side).

## C) Creazione Meet in insert (vedi snippet sopra) + email copy coerente

* In `mailer.py` aggiorna `create_text_body/create_html_body` per dire “Collegati al seguente link Meet …” senza istruzioni sulla creazione manuale.

# Docker/Compose

* `depends_on` non garantisce readiness di Redis. Se lo userai per lo stato, aggiungi un **retry** di connessione lato app (backoff).
* Valuta un **healthcheck** per il servizio `chatbot`.
* Porta: già esponi `8000:8000`. Ok.

# Requisiti Python

Assicurati che in `requirements.txt` ci siano almeno:

```
fastapi
uvicorn[standard]
python-dotenv
pydantic>=2
google-api-python-client
google-auth
google-auth-oauthlib
openai
redis
```

(Se resti su Pydantic v1, adegua la versione di FastAPI. Consiglio Pydantic v2 + FastAPI recente.)

---

Se vuoi, posso:

* fornirti lo **snippet Redis** per persistere `conversation_state`,
* darti la versione completa di `available_slots` su range,
* proporti un **refactor “safe\_\*”** pulito,
* prepararti un **diff** che rimuove i duplicati in `chat.py` e aggiorna il flow Meet.
