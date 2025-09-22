# Test del Chatbot

Questa guida descrive come testare tutte le funzionalità del chatbot.

## Prerequisiti per il test

1. Ambiente di sviluppo configurato
2. Tutte le dipendenze installate
3. File `.env` configurato con credenziali di test
4. Calendario Google di test condiviso con il service account

## Test delle API

### 1. Test dell'endpoint di salute

```bash
curl -X GET "http://localhost:8000/health"
```

Dovrebbe restituire:
```json
{"status": "ok"}
```

### 2. Test della chat

```bash
curl -X POST "http://localhost:8000/api/chat/" \
  -H "Authorization: Bearer token_segreto_per_autenticazione" \
  -H "Content-Type: application/json" \
  -d '{"message": "Ciao, come posso prenotare un appuntamento?", "user_id": "test_user_123"}'
```

### 3. Test della conferma appuntamento

```bash
curl -X POST "http://localhost:8000/api/chat/confirm_appointment" \
  -H "Authorization: Bearer token_segreto_per_autenticazione" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "test_user_123",
    "name": "Mario Rossi",
    "email": "mario.rossi@example.com",
    "date": "2023-12-15",
    "time": "10:00"
  }'
```

### 4. Test degli slot disponibili

```bash
curl -X POST "http://localhost:8000/api/calendar/available_slots" \
  -H "Authorization: Bearer token_segreto_per_autenticazione" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "test_user_123",
    "start_date": "2023-12-15",
    "end_date": "2023-12-22"
  }'
```

## Test del frontend

### 1. Verifica del caricamento del widget

Apri il browser e vai a `http://localhost:8000`. Dovresti vedere:
- Il pulsante flottante "💬 Chatta con noi"
- Lo stile corretto del widget
- La finestra modale che si apre al click

### 2. Test della chat

1. Clicca sul pulsante della chat
2. Invia un messaggio di test
3. Verifica che la risposta appaia correttamente
4. Verifica lo scorrimento automatico dei messaggi

### 3. Test della prenotazione

1. Invia un messaggio che richiede una prenotazione
2. Verifica che venga riconosciuta l'intenzione di prenotazione
3. Clicca sul link di conferma
4. Verifica che l'appuntamento venga creato nel calendario
5. Controlla l'email di conferma

## Test automatizzati

### Creazione di test con Pytest

Crea un file `test_chatbot.py`:

```python
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
AUTH_TOKEN = "token_segreto_per_autenticazione"

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

def test_chat_endpoint():
    response = client.post(
        "/api/chat/",
        headers={"Authorization": f"Bearer {AUTH_TOKEN}"},
        json={
            "message": "Ciao",
            "user_id": "test_user"
        }
    )
    assert response.status_code == 200
    assert "response" in response.json()

def test_unauthorized_access():
    # Test senza token
    response = client.post("/api/chat/", json={"message": "Ciao", "user_id": "test_user"})
    assert response.status_code == 403

    # Test con token errato
    response = client.post(
        "/api/chat/",
        headers={"Authorization": "Bearer token_errato"},
        json={"message": "Ciao", "user_id": "test_user"}
    )
    assert response.status_code == 401
```

Esegui i test con:

```bash
pytest test_chatbot.py -v
```

## Test di integrazione

### 1. Test con OpenAI

Verifica che le risposte dell'API OpenAI siano appropriate:
1. Invia domande generali
2. Invia richieste di prenotazione
3. Verifica il riconoscimento delle intenzioni

### 2. Test con Google Calendar

1. Verifica che gli eventi vengano creati correttamente
2. Verifica che i link Google Meet siano generati
3. Verifica che gli slot disponibili siano calcolati correttamente

### 3. Test con SMTP

1. Verifica che le email di conferma vengano inviate
2. Verifica il contenuto delle email
3. Verifica il formato HTML e testo

## Test di carico

Utilizza strumenti come Locust per testare il comportamento sotto carico:

```python
# locustfile.py
from locust import HttpUser, task, between

class ChatbotUser(HttpUser):
    wait_time = between(1, 5)
    
    def on_start(self):
        self.token = "token_segreto_per_autenticazione"
    
    @task
    def chat_message(self):
        self.client.post(
            "/api/chat/",
            headers={"Authorization": f"Bearer {self.token}"},
            json={
                "message": "Ciao, vorrei prenotare un appuntamento",
                "user_id": "locust_test_user"
            }
        )
```

Esegui con:
```bash
locust -f locustfile.py
```

## Verifica dei log

Controlla che i log vengano scritti correttamente:

```bash
tail -f logs/chat.log
```

Dovresti vedere:
- Timestamp dei messaggi
- ID utente
- Messaggi inviati e ricevuti
- Informazioni sugli appuntamenti confermati

## Checklist finale di test

- [ ] L'applicazione si avvia correttamente
- [ ] Tutti gli endpoint API rispondono
- [ ] L'autenticazione funziona correttamente
- [ ] La chat con OpenAI funziona
- [ ] La prenotazione crea eventi nel calendario
- [ ] I link Google Meet vengono generati
- [ ] Le email di conferma vengono inviate
- [ ] Il frontend si carica e funziona
- [ ] I log vengono scritti correttamente
- [ ] I test automatizzati passano
- [ ] L'applicazione funziona in Docker
- [ ] Il deployment con Docker Compose funziona

Completando tutti questi test, puoi essere sicuro che il chatbot funzioni correttamente in produzione.