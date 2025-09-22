# Documentazione API del Chatbot

## Autenticazione

Tutti gli endpoint richiedono l'autenticazione tramite Bearer Token:

```
Authorization: Bearer TOKEN
```

## Endpoint Chat

### POST `/api/chat/`

Invia un messaggio alla chat e riceve una risposta.

**Corpo della richiesta:**
```json
{
  "message": "string",
  "user_id": "string"
}
```

**Risposta:**
```json
{
  "response": "string",
  "appointment_details": {
    "name": "string",
    "email": "string",
    "date": "string",
    "time": "string"
  }
}
```

### POST `/api/chat/confirm_appointment`

Conferma un appuntamento e lo aggiunge al calendario.

**Corpo della richiesta:**
```json
{
  "user_id": "string",
  "name": "string",
  "email": "string",
  "date": "string",
  "time": "string"
}
```

**Risposta:**
```json
{
  "success": true,
  "meeting_link": "string",
  "message": "string"
}
```

## Endpoint Calendario

### POST `/api/calendar/available_slots`

Ottiene gli slot disponibili per le prenotazioni.

**Corpo della richiesta:**
```json
{
  "user_id": "string",
  "start_date": "string",
  "end_date": "string"
}
```

**Risposta:**
```json
{
  "slots": [
    {
      "start_time": "string",
      "end_time": "string"
    }
  ]
}
```

### POST `/api/calendar/authenticate`

Esegue l'autenticazione OAuth2 con Google Calendar (da usare solo per il setup iniziale).

**Risposta:**
```json
{
  "message": "string"
}
```

## Modelli di Dati

### ChatMessage
```json
{
  "message": "string",
  "user_id": "string"
}
```

### ChatResponse
```json
{
  "response": "string",
  "appointment_details": {
    "name": "string",
    "email": "string",
    "date": "string",
    "time": "string"
  }
}
```

### AppointmentRequest
```json
{
  "user_id": "string",
  "name": "string",
  "email": "string",
  "date": "string",
  "time": "string"
}
```

### AvailableSlotsResponse
```json
{
  "slots": [
    {
      "start_time": "string",
      "end_time": "string"
    }
  ]
}
```

### ConfirmAppointmentResponse
```json
{
  "success": true,
  "meeting_link": "string",
  "message": "string"
}
```