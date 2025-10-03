#################################
docker-compose.yml
#################################

version: '3.8'

services:
  chatbot:
    build: .
    ports:
      - "8000:8000"
    env_file:
      - .env
    volumes:
      - ./logs:/app/logs
      - ./credentials:/app/credentials
      - ./.env:/app/.env:ro  # Monta il file .env anche nel container
    depends_on:
      - redis

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"


#################################
Dockerfile
##################################

FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]


##################################
.env
##################################

# File di esempio per le variabili d'ambiente
# Copia questo file in .env e modifica i valori con quelli reali

# Configurazione API
OPENAI_API_KEY=sk-...
CHATBOT_API_TOKEN=token_segreto_per_autenticazione

# Configurazione Google Calendar API (OAuth2)
GOOGLE_CALENDAR_ID=primary
GOOGLE_CLIENT_ID=tuo_client_id_google
GOOGLE_CLIENT_SECRET=tuo_client_secret_google
GOOGLE_PROJECT_ID=tuo_project_id_google

# Configurazione fasce orarie disponibili (lunedi=0, domenica=6)
# Formato: giorno:start-end,start-end;giorno:start-end
# Esempio: 0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00
AVAILABLE_TIME_SLOTS=0:09:00-12:00,14:00-18:00;1:09:00-12:00,14:00-18:00;2:09:00-12:00,14:00-18:00;3:09:00-12:00,14:00-18:00;4:09:00-12:00,14:00-18:00

# Email aggiuntiva da includere negli inviti
ADDITIONAL_INVITEE_EMAIL=

# Configurazione Email
# Opzione 1: Provider specifico (yahoo, gmail, sendgrid)
EMAIL_PROVIDER=yahoo
SMTP_USERNAME=tuo_indirizzo@yahoo.com
SMTP_PASSWORD=app_password_yahoo
EMAIL_SENDER=tuo_indirizzo@yahoo.com

# Opzione 2: Configurazione SMTP generica (decommenta se usi questa opzione)
# EMAIL_PROVIDER=generic
# SMTP_SERVER=smtp.tuo-provider.com
# SMTP_PORT=587
# SMTP_USERNAME=tuo_indirizzo@email.com
# SMTP_PASSWORD=la_tua_password
# EMAIL_SENDER=tuo_indirizzo@email.com

# Opzione 3: SendGrid (decommenta se usi SendGrid)
# EMAIL_PROVIDER=sendgrid
# SENDGRID_API_KEY=SG.xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# EMAIL_SENDER=tuo_indirizzo@email.com

# Porta dell'applicazione
PORT=8000


#######################################
auth.py
#######################################

import os
from dotenv import load_dotenv
from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

# Carica le variabili d'ambiente
load_dotenv()

# Configura la sicurezza con Bearer Token
security = HTTPBearer()

def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    """
    Verifica che il token fornito sia valido.
    """
    correct_token = os.getenv("CHATBOT_API_TOKEN")
    
    if not correct_token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token non configurato nel server"
        )
    
    if credentials.credentials != correct_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token non valido",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    return True


#################################
calendar_api.py
###################################

import os
import json
from datetime import datetime, timedelta, timezone
from typing import List, Dict
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from fastapi import APIRouter, HTTPException, status
from schemas import (
    AppointmentSlotsRequest,
    AvailableSlotsResponse,
    AppointmentSlot,
    CheckAvailabilityRequest,
    SuggestSlotsRequest
)
import logging
import re
from zoneinfo import ZoneInfo

# Configura il logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Carica le variabili d'ambiente
load_dotenv()

# Crea il router per le API del calendario
router = APIRouter(prefix="/calendar", tags=["calendar"])

# Configura le credenziali per Google Calendar API
CLIENT_SECRET_FILE = "credentials/client_secret.json"  # File con le credenziali OAuth2
CALENDAR_ID = os.getenv('GOOGLE_CALENDAR_ID')
ADDITIONAL_INVITEE_EMAIL = os.getenv('ADDITIONAL_INVITEE_EMAIL', '')
AVAILABLE_TIME_SLOTS = os.getenv('AVAILABLE_TIME_SLOTS', '')

SCOPES = ['https://www.googleapis.com/auth/calendar']

# ===== Helpers timezone/RFC3339 =====

LOCAL_TZ = ZoneInfo("Europe/Rome")

def local_tz() -> ZoneInfo:
    return LOCAL_TZ

def to_utc(dt: datetime) -> datetime:
    """Converte un datetime (naive = locale Rome) in UTC aware."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=local_tz())
    return dt.astimezone(timezone.utc)

def to_rfc3339_z(dt: datetime) -> str:
    """Ritorna RFC3339 in UTC con suffisso Z, secondi inclusi."""
    dt_utc = to_utc(dt)
    # Python 3.11: isoformat(timespec="seconds")
    iso = dt_utc.replace(microsecond=0).isoformat()
    # isoformat su oggetti UTC rende +00:00: sostituiamo con Z
    return iso.replace("+00:00", "Z")

# ====================================

def parse_time_slots(time_slots_str: str) -> Dict[int, List[tuple]]:
    """
    Parsa la stringa delle fasce orarie disponibili.
    Formato: giorno:start-end,start-end;giorno:start-end
    Esempio: 0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00
    """
    logger.info(f"Parsing time slots string: {time_slots_str}")

    if not time_slots_str:
        # Default: Lun-Ven 09:00-18:00
        default_slots = {
            0: [(9, 0, 18, 0)],
            1: [(9, 0, 18, 0)],
            2: [(9, 0, 18, 0)],
            3: [(9, 0, 18, 0)],
            4: [(9, 0, 18, 0)]
        }
        logger.info(f"No time slots configured, using default: {default_slots}")
        return default_slots

    available_slots = {}
    days = time_slots_str.split(';')

    for day_config in days:
        if ':' in day_config:
            day_str, slots_str = day_config.split(':', 1)
            day = int(day_str)
            slots = []

            for slot_str in slots_str.split(','):
                if '-' in slot_str:
                    start_str, end_str = slot_str.split('-')
                    start_hour, start_minute = map(int, start_str.split(':'))
                    end_hour, end_minute = map(int, end_str.split(':'))
                    slots.append((start_hour, start_minute, end_hour, end_minute))

            available_slots[day] = slots

    logger.info(f"Parsed available slots: {available_slots}")
    return available_slots

def is_valid_email(email: str) -> bool:
    """
    Verifica che l'indirizzo email sia valido
    """
    if not email:
        return False

    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    is_valid = re.match(pattern, email) is not None
    logger.info(f"Email validation for '{email}': {'valid' if is_valid else 'invalid'}")
    return is_valid

def get_calendar_service():
    """
    Crea e restituisce il servizio per Google Calendar API usando OAuth2.
    """
    try:
        # Per un'applicazione server reale, dovresti avere un token di accesso salvato
        if os.path.exists("credentials/token.json"):
            creds = Credentials.from_authorized_user_file("credentials/token.json", SCOPES)
            service = build('calendar', 'v3', credentials=creds)
            logger.info("Calendar service created successfully")
            return service
        else:
            # Se non abbiamo il token, mostriamo un messaggio
            logger.warning("Token OAuth2 non trovato. Esegui l'autenticazione OAuth2 per ottenere i permessi.")
            return None
    except Exception as e:
        logger.error(f"Errore nella creazione del servizio Calendar: {str(e)}")
        return None

def authenticate_oauth2():
    """
    Esegue l'autenticazione OAuth2 e salva le credenziali.
    """
    try:
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
        creds = flow.run_local_server(port=0)

        with open("credentials/token.json", "w") as token:
            token.write(creds.to_json())

        logger.info("Autenticazione OAuth2 completata con successo")
        return build('calendar', 'v3', credentials=creds)

    except Exception as e:
        logger.error(f"Errore nell'autenticazione OAuth2: {str(e)}")
        raise

def is_time_in_available_slots(day_of_week: int, hour: int, minute: int) -> bool:
    """
    Verifica se un orario specifico è all'interno delle fasce orarie disponibili.
    """
    available_slots = parse_time_slots(AVAILABLE_TIME_SLOTS)

    # Se non ci sono configurazioni specifiche, tutto è disponibile
    if not available_slots:
        logger.info("No time slots configured, all times are available")
        return True

    # Se il giorno non è configurato, non è disponibile
    if day_of_week not in available_slots:
        logger.info(f"Day {day_of_week} not configured, time not available")
        return False

    # Controlla se l'orario è in una delle fasce disponibili
    for start_hour, start_minute, end_hour, end_minute in available_slots[day_of_week]:
        if (hour > start_hour or (hour == start_hour and minute >= start_minute)) and \
           (hour < end_hour or (hour == end_hour and minute <= end_minute)):
            logger.info(f"Time {hour}:{minute} is within available slot {start_hour}:{start_minute}-{end_hour}:{end_minute}")
            return True

    logger.info(f"Time {hour}:{minute} is not within any available slots for day {day_of_week}")
    return False

# ===== FreeBusy helper =====

def _is_busy(service, start_dt: datetime, end_dt: datetime) -> bool:
    """
    Ritorna True se esiste qualsiasi evento (incl. all-day, ricorrenze, eventi iniziati prima)
    che si sovrappone allo slot [start_dt, end_dt).
    Accetta datetime naive (interpretati Europe/Rome) o aware.
    """
    body = {
        "timeMin": to_rfc3339_z(start_dt),
        "timeMax": to_rfc3339_z(end_dt),
        "items": [{"id": CALENDAR_ID}],
    }
    fb = service.freebusy().query(body=body).execute()
    cal = fb.get("calendars", {}).get(CALENDAR_ID, {})
    busy = cal.get("busy", [])
    logger.info(f"FreeBusy busy windows: {busy}")
    return len(busy) > 0

# ===========================

def get_available_slots_for_day(target_date: datetime) -> List[AppointmentSlot]:
    """
    Recupera tutti gli slot disponibili per una data specifica,
    rispettando le fasce orarie configurate.
    target_date: datetime riferito al giorno richiesto (naive = Europe/Rome).
    """
    logger.info(f"Getting available slots for date: {target_date}")

    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")

        # Normalizza a mezzanotte locale se arriva con ora
        if target_date.tzinfo is None:
            target_date = target_date.replace(tzinfo=local_tz())
        target_date_local = target_date.astimezone(local_tz())

        day_of_week = target_date_local.weekday()
        available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)

        # Intervallo lavorativo
        if not available_slots_config:
            work_start_hour, work_start_minute = 9, 0
            work_end_hour, work_end_minute = 18, 0
            logger.info("Using default work hours: 09:00-18:00")
        else:
            if day_of_week not in available_slots_config:
                logger.info(f"Day {day_of_week} not configured, no available slots")
                return []

            # Uso la prima fascia per generare la scansione di base; la validazione puntuale
            # su ogni slot la facciamo con is_time_in_available_slots(...)
            first_slot = available_slots_config[day_of_week][0]
            work_start_hour, work_start_minute = first_slot[0], first_slot[1]
            work_end_hour, work_end_minute = first_slot[2], first_slot[3]
            logger.info(f"Using configured work hours: {work_start_hour}:{work_start_minute}-{work_end_hour}:{work_end_minute}")

        # Genera gli slot di 30 minuti nel giorno richiesto
        slot_time = target_date_local.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
        end_time = target_date_local.replace(hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0)

        available_slots: List[AppointmentSlot] = []
        slot_duration = 30  # minuti

        while slot_time < end_time:
            if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute):
                slot_end_time = slot_time + timedelta(minutes=slot_duration)

                # Salta slot nel passato
                if slot_time < datetime.now(local_tz()):
                    slot_time = slot_end_time
                    continue

                # Usa FreeBusy per verificare sovrapposizioni
                if not _is_busy(service, slot_time, slot_end_time):
                    available_slots.append(AppointmentSlot(
                        start_time=to_rfc3339_z(slot_time),
                        end_time=to_rfc3339_z(slot_end_time)
                    ))
                    logger.info(f"Slot available: {slot_time}")
                else:
                    logger.info(f"Slot busy: {slot_time}")
            else:
                logger.info(f"Slot not in configured time slots: {slot_time}")

            slot_time = slot_time + timedelta(minutes=slot_duration)

        logger.info(f"Found {len(available_slots)} available slots for {target_date_local.date()}")
        return available_slots

    except Exception as e:
        logger.error(f"Errore nel recupero degli slot disponibili per {target_date}: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nel recupero degli slot disponibili: {str(e)}"
        )

def check_availability(date: str, time: str, duration: int = 30) -> dict:
    """
    Verifica se uno slot specifico è disponibile.
    Restituisce un dizionario con 'available' e 'message'.
    """
    logger.info(f"Checking availability for date: {date}, time: {time}, duration: {duration}")

    try:
        # Costruisci datetime locale Europe/Rome (naive -> locale)
        start_dt_local = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
        end_dt_local = start_dt_local + timedelta(minutes=duration)

        # Blocco prenotazioni nel passato
        now_local = datetime.now(local_tz())
        if start_dt_local < now_local:
            return {"available": False, "message": "Non è possibile prenotare nel passato"}

        # Verifica finestre orarie consentite
        day_of_week = start_dt_local.weekday()
        logger.info(f"Checking if time {time} is in available slots for day {day_of_week}")

        if not is_time_in_available_slots(day_of_week, start_dt_local.hour, start_dt_local.minute):
            return {"available": False, "message": "L'orario richiesto non è nei giorni/orari disponibili per le prenotazioni"}

        # Servizio Calendar
        service = get_calendar_service()
        if not service:
            return {"available": False, "message": "Servizio Calendar non disponibile"}

        # FreeBusy check
        is_busy = _is_busy(service, start_dt_local, end_dt_local)
        if not is_busy:
            logger.info(f"Slot available (freebusy): {start_dt_local} - {end_dt_local}")
            return {"available": True, "message": "Slot disponibile"}
        else:
            logger.info(f"Slot occupied (freebusy): {start_dt_local} - {end_dt_local}")
            return {"available": False, "message": "Slot occupato"}

    except ValueError as ve:
        logger.error(f"Value error in availability check: {str(ve)}")
        return {"available": False, "message": f"Formato data/ora non valido: {str(ve)}"}
    except Exception as e:
        logger.error(f"Errore nella verifica della disponibilità: {str(e)}")
        return {"available": False, "message": f"Errore nella verifica della disponibilità: {str(e)}"}

def suggest_alternative_slots(date: str, user_id: str = None, preferred_count: int = 10) -> dict:
    """
    Suggerisce slot alternativi vicini alla data richiesta,
    rispettando le fasce orarie configurate.
    """
    logger.info(f"Suggesting alternative slots for date: {date}, preferred_count: {preferred_count}")

    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")

        # Data base locale
        target_date_local = datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=local_tz())

        suggested_slots: List[AppointmentSlot] = []

        for day_offset in range(14):
            current_date = (target_date_local + timedelta(days=day_offset))
            day_of_week = current_date.weekday()
            available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)

            if not available_slots_config:
                day_windows = [(9, 0, 18, 0)]
            else:
                if day_of_week not in available_slots_config:
                    continue
                day_windows = available_slots_config[day_of_week]

            for (work_start_hour, work_start_minute, work_end_hour, work_end_minute) in day_windows:
                slot_time = current_date.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
                end_time = current_date.replace(hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0)

                while slot_time < end_time and len(suggested_slots) < preferred_count:
                    slot_end_time = slot_time + timedelta(minutes=30)

                    # Skip passato
                    if slot_time < datetime.now(local_tz()):
                        slot_time = slot_end_time
                        continue

                    if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute) and not _is_busy(service, slot_time, slot_end_time):
                        suggested_slots.append(AppointmentSlot(
                            start_time=to_rfc3339_z(slot_time),
                            end_time=to_rfc3339_z(slot_end_time)
                        ))
                        logger.info(f"Suggested available slot: {slot_time}")

                    slot_time = slot_end_time

                if len(suggested_slots) >= preferred_count:
                    break

            if len(suggested_slots) >= preferred_count:
                break

        logger.info(f"Found {len(suggested_slots)} suggested slots")
        return {"slots": suggested_slots}

    except Exception as e:
        logger.error(f"Errore nel suggerire slot alternativi: {str(e)}")
        return {"slots": []}

def create_meet_link(service, event_id: str) -> str:
    """
    Crea un link Google Meet per un evento esistente.
    """
    try:
        conference_request = {
            'conferenceData': {
                'createRequest': {
                    'requestId': f"meet-{datetime.now().timestamp()}",
                    'conferenceSolutionKey': {
                        'type': 'hangoutsMeet'
                    }
                }
            }
        }

        event = service.events().patch(
            calendarId=CALENDAR_ID,
            eventId=event_id,
            body=conference_request,
            conferenceDataVersion=1
        ).execute()

        meeting_link = event.get('hangoutLink', 'https://meet.google.com')
        return meeting_link

    except Exception as e:
        logger.warning(f"Impossibile creare link Meet: {str(e)}")
        return "https://meet.google.com"

def create_appointment(name: str, email: str, date: str, time: str) -> Dict:
    """
    Crea un appuntamento nel Google Calendar con link Google Meet.
    """
    try:
        # Verifica che l'email sia valida
        if not is_valid_email(email):
            raise ValueError(f"Indirizzo email non valido: {email}")

        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")

        # Date/Time locale Europe/Rome
        start_dt_local = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
        end_dt_local = start_dt_local + timedelta(minutes=30)

        # Crea l'evento
        event = {
            'summary': f'Appuntamento con {name}',
            'location': 'Videochiamata Google Meet',
            'description': f'Appuntamento con {name} ({email})',
            'start': {
                'dateTime': start_dt_local.isoformat(),
                'timeZone': 'Europe/Rome',
            },
            'end': {
                'dateTime': end_dt_local.isoformat(),
                'timeZone': 'Europe/Rome',
            },
            'reminders': {
                'useDefault': False,
                'overrides': [
                    {'method': 'email', 'minutes': 24 * 60},  # 1 giorno prima
                    {'method': 'popup', 'minutes': 30},       # 30 minuti prima
                ],
            }
        }

        # Invitati
        if is_valid_email(email):
            event['attendees'] = [{'email': email}]

        if ADDITIONAL_INVITEE_EMAIL and is_valid_email(ADDITIONAL_INVITEE_EMAIL):
            event.setdefault('attendees', []).append({'email': ADDITIONAL_INVITEE_EMAIL})

        # Inserisce l'evento
        event = service.events().insert(
            calendarId=CALENDAR_ID,
            body=event,
            sendUpdates='all',
            conferenceDataVersion=1  # prepariamo il campo per la conferenza
        ).execute()

        event_id = event.get('id', '')

        # Crea il link Meet
        meeting_link = create_meet_link(service, event_id)

        # Aggiorna descrizione con link
        if meeting_link:
            updated_event = {
                'description': f'Appuntamento con {name} ({email})\n\nLink per la videochiamata: {meeting_link}'
            }
            service.events().patch(
                calendarId=CALENDAR_ID,
                eventId=event_id,
                body=updated_event
            ).execute()

        return {
            "event_id": event_id,
            "meeting_link": meeting_link
        }

    except ValueError as e:
        logger.error(f"Errore di validazione: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Errore di validazione: {str(e)}"
        )
    except Exception as e:
        logger.error(f"Errore nella creazione dell'appuntamento: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nella creazione dell'appuntamento: {str(e)}"
        )

@router.post("/available_slots", response_model=AvailableSlotsResponse)
async def get_appointment_slots(request: AppointmentSlotsRequest):
    """
    Endpoint per ottenere gli slot disponibili per le prenotazioni.
    """
    # Questo endpoint può essere implementato se necessario
    # Per ora restituiamo una lista vuota
    return AvailableSlotsResponse(slots=[])

@router.post("/check_availability")
async def check_slot_availability(request: CheckAvailabilityRequest):
    """
    Endpoint per verificare la disponibilità di uno slot specifico.
    """
    result = check_availability(request.date, request.time, request.duration)
    return result

@router.post("/suggest_slots")
async def suggest_alternative_slots_endpoint(request: SuggestSlotsRequest):
    """
    Endpoint per suggerire slot alternativi.
    """
    slots = suggest_alternative_slots(request.date, request.user_id, request.preferred_count)
    return slots

@router.post("/authenticate")
async def authenticate():
    """
    Endpoint per eseguire l'autenticazione OAuth2.
    """
    try:
        service = authenticate_oauth2()
        return {"message": "Autenticazione completata con successo"}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nell'autenticazione: {str(e)}"
        )


#######################
chat.py
#########################

import os
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional
from dotenv import load_dotenv
from openai import OpenAI
from fastapi import APIRouter, HTTPException, status, Request
from schemas import ChatMessage, ChatResponse, AppointmentRequest
from calendar_api import (
    create_appointment,
    check_availability,
    suggest_alternative_slots,
    get_available_slots_for_day
)

# Carica le variabili d'ambiente
load_dotenv()

# Configura il logging
logging.basicConfig(
    filename='logs/chat.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)

# Inizializza il client OpenAI
openai_client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# Crea il router per le API di chat
router = APIRouter(prefix="/chat", tags=["chat"])

# Dizionario per memorizzare lo stato della conversazione
conversation_state = {}

SYSTEM_PROMPT = """
Sei un assistente virtuale professionale per la prenotazione di appuntamenti. 
Il tuo compito è guidare l'utente attraverso un processo di prenotazione strutturato.

SEGUI QUESTO PROCESSO ESATTAMENTE:

PASSO 1: RACCOLTA INFORMAZIONI
Chiedi e raccogli queste informazioni essenziali:
- Nome completo dell'utente
- Indirizzo email valido
- Data e ora preferita per l'appuntamento

PASSO 2: VERIFICA DISPONIBILITÀ IN TEMPO REALE
Dopo aver raccolto tutte le informazioni:
1. Verifica immediatamente se lo slot richiesto è disponibile
2. Controlla che sia nei giorni/orari consentiti
3. Se non è disponibile, suggerisci alternative subito
4. Se è disponibile, procedi al passo successivo

PASSO 3: CONFERMA DETTAGLI
Riepiloga tutte le informazioni:
- Nome: [nome]
- Email: [email]
- Data: [data]
- Ora: [ora]
Chiedi conferma esplicita: "Confermi questi dettagli per la prenotazione?"

PASSO 4: CREAZIONE APPUNTAMENTO
Solo dopo la conferma esplicita, procedi con la creazione.

RICORDA:
- Mantieni memoria della conversazione
- Non chiedere informazioni già fornite
- Verifica SEMPRE la disponibilità PRIMA di confermare
- Se uno slot non è disponibile, suggerisci alternative immediatamente
- Sii cortese ma professionale
- Usa un linguaggio chiaro e semplice

QUANDO HAI TUTTE LE INFORMAZIONI E HAI VERIFICATO LA DISPONIBILITÀ, RISPONDI CON UN JSON NEL FORMATO:
{
  "appointment_details": {
    "name": "Nome completo",
    "email": "email@valida.com",
    "date": "YYYY-MM-DD",
    "time": "HH:MM"
  }
}

NON AGGIUNGERE ALTRO AL MESSAGGIO QUANDO FORNISCI I DETTAGLI DELL'APPUNTAMENTO.
"""

# ---------- UTIL / WRAPPERS ----------

try:
    from zoneinfo import ZoneInfo  # Python 3.9+
except Exception:
    ZoneInfo = None

def make_rfc3339(date_str: str, time_str: str, tz_name: str = "Europe/Rome") -> (str, str):
    """
    Converte (YYYY-MM-DD, HH:MM) in (start_iso, end_iso) RFC3339 di 30 minuti.
    Se ZoneInfo non è disponibile, ritorna ISO senza offset.
    """
    try:
        hour, minute = map(int, time_str.split(":"))
        year, month, day = map(int, date_str.split("-"))
        if ZoneInfo:
            tz = ZoneInfo(tz_name)
            start_dt = datetime(year, month, day, hour, minute, tzinfo=tz)
        else:
            # Fallback: naive
            start_dt = datetime(year, month, day, hour, minute)
        end_dt = start_dt + timedelta(minutes=30)
        start_iso = start_dt.isoformat()
        end_iso = end_dt.isoformat()
        return start_iso, end_iso
    except Exception as e:
        logging.error(f"Errore make_rfc3339: {e}")
        start_iso = f"{date_str}T{time_str}:00"
        return start_iso, start_iso

def safe_check_availability(date_str: str, time_str: str) -> Dict:
    """
    Prova:
      1) check_availability(start_rfc3339=..., end_rfc3339=...)
      2) check_availability(start=..., end=...)
      3) check_availability(date_str, time_str)
    """
    start_iso, end_iso = make_rfc3339(date_str, time_str)
    try:
        return check_availability(start_rfc3339=start_iso, end_rfc3339=end_iso)  # type: ignore
    except TypeError:
        pass
    except Exception as e:
        logging.warning(f"check_availability RFC3339 ha dato errore: {e}")
    try:
        return check_availability(start=start_iso, end=end_iso)  # type: ignore
    except TypeError:
        pass
    except Exception as e:
        logging.warning(f"check_availability start/end ha dato errore: {e}")
    return check_availability(date_str, time_str)  # type: ignore

def safe_create_appointment(name: str, email: str, date_str: str, time_str: str) -> Dict:
    """
    Prova:
      1) create_appointment(name=..., email=..., start_rfc3339=..., end_rfc3339=...)
      2) create_appointment(name=..., email=..., start=..., end=...)
      3) create_appointment(name, email, date_str, time_str)
    """
    start_iso, end_iso = make_rfc3339(date_str, time_str)
    try:
        return create_appointment(name=name, email=email, start_rfc3339=start_iso, end_rfc3339=end_iso)  # type: ignore
    except TypeError:
        pass
    except Exception as e:
        logging.warning(f"create_appointment RFC3339 ha dato errore: {e}")
    try:
        return create_appointment(name=name, email=email, start=start_iso, end=end_iso)  # type: ignore
    except TypeError:
        pass
    except Exception as e:
        logging.warning(f"create_appointment start/end ha dato errore: {e}")
    return create_appointment(name, email, date_str, time_str)  # type: ignore

# ---------- STATE HELPERS ----------

def get_conversation_context(user_id: str) -> Dict:
    """Recupera il contesto della conversazione per un utente"""
    return conversation_state.get(user_id, {
        "step": "greeting",
        "name": None,
        "email": None,
        "date": None,
        "time": None,
        "messages": [],
        "suggested_options": []  # elenco di dict {"date": "...", "time": "..."}
    })

def update_conversation_context(user_id: str, updates: Dict):
    """Aggiorna il contesto della conversazione per un utente"""
    if user_id not in conversation_state:
        conversation_state[user_id] = {
            "step": "greeting",
            "name": None,
            "email": None,
            "date": None,
            "time": None,
            "messages": [],
            "suggested_options": []
        }
    conversation_state[user_id].update(updates)
    if len(conversation_state[user_id]["messages"]) > 10:
        conversation_state[user_id]["messages"] = conversation_state[user_id]["messages"][-10:]

# ---------- SUGGERIMENTI VICINI ----------

def find_nearby_free_slots(date_str: str, time_str: str, include_next_day: bool = True, max_count: int = 6) -> List[Dict[str, str]]:
    """
    Trova slot vicini allo slot richiesto:
    - stesso giorno: -60, -30, +30, +60 minuti (se liberi)
    - giorno dopo: stessa ora (+/-30 min) se liberi
    Restituisce lista di dict {"date": "YYYY-MM-DD", "time": "HH:MM"} ordinata per vicinanza.
    """
    results: List[Dict[str, str]] = []
    try:
        base_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    except Exception:
        return results

    # helper interno
    def try_add(dt: datetime):
        d = dt.strftime("%Y-%m-%d")
        t = dt.strftime("%H:%M")
        chk = safe_check_availability(d, t)
        if chk.get("available"):
            # evita duplicati
            if not any(x["date"] == d and x["time"] == t for x in results):
                results.append({"date": d, "time": t})

    # stesso giorno (±60, ±30, +30, +60) mantenendo la stessa data
    for minutes in (-60, -30, 30, 60):
        cand = base_dt + timedelta(minutes=minutes)
        if cand.date() == base_dt.date():
            try_add(cand)
        if len(results) >= max_count:
            break

    # giorno dopo: stessa ora e +/-30
    if include_next_day and len(results) < max_count:
        for minutes in (0, 30, -30):
            cand = base_dt + timedelta(days=1, minutes=minutes)
            try_add(cand)
            if len(results) >= max_count:
                break

    return results[:max_count]

def build_unavailable_response(context: Dict, user_id: str, reason_message: Optional[str] = None) -> str:
    """
    Costruisce il testo quando lo slot richiesto è occupato:
    - prova prima slot vicini e domani stessa ora
    - salva le opzioni in context["suggested_options"]
    - chiude chiedendo 'oppure quali data e ora preferiresti?'
    """
    req_date = context.get("date")
    req_time = context.get("time")

    nearby = find_nearby_free_slots(req_date, req_time, include_next_day=True, max_count=6)
    context["suggested_options"] = nearby
    context["step"] = "suggesting_alternatives"
    update_conversation_context(user_id, context)

    prefix = f"Purtroppo lo slot del {req_date} alle {req_time} è già impegnato."
    if reason_message:
        prefix += f" ({reason_message})"

    if nearby:
        # elenco numerato
        lines = [prefix, "", "Ti propongo subito alcune alternative vicine:"]
        for i, opt in enumerate(nearby, 1):
            d = datetime.strptime(opt["date"], "%Y-%m-%d").strftime("%d/%m/%Y")
            lines.append(f"{i}. {d} alle {opt['time']}")
        lines.append("")
        lines.append("Puoi rispondere con il numero dell'opzione desiderata,")
        lines.append("oppure quali data e ora preferiresti?")
        return "\n".join(lines)

    # Se non ho trovato vicini, lascio che il vecchio codice proponga l'intera giornata/altre date
    return ""

def handle_alternative_selection(user_id: str, user_message: str, context: Dict) -> Optional[ChatResponse]:
    """
    Gestisce la scelta dell'utente quando siamo nello step 'suggesting_alternatives':
    - se l'utente risponde con un numero valido -> imposta data/ora e chiede conferma
    - se l'utente dice 'no' -> chiede nuova data/ora
    """
    if context.get("step") != "suggesting_alternatives":
        return None

    msg = user_message.strip().lower()

    # no / rifiuto
    if msg in {"no", "n", "no grazie", "nessuno"}:
        text = "Nessun problema. Indicami una nuova data (YYYY-MM-DD) e ora (HH:MM) preferite."
        context["messages"].append({"role": "assistant", "content": text})
        update_conversation_context(user_id, context)
        return ChatResponse(response=text, appointment_details=None)

    # numero scelto
    import re
    m = re.search(r"\b(\d{1,2})\b", msg)
    if m:
        idx = int(m.group(1)) - 1
        options = context.get("suggested_options") or []
        if 0 <= idx < len(options):
            sel = options[idx]
            sel_date, sel_time = sel["date"], sel["time"]

            # ricontrollo prima di confermare
            chk = safe_check_availability(sel_date, sel_time)
            if chk.get("available"):
                context["date"] = sel_date
                context["time"] = sel_time
                context["step"] = "confirming"
                update_conversation_context(user_id, context)
                response_text = (
                    "Perfetto! Ho selezionato questa soluzione:\n\n"
                    f"- Nome: {context.get('name')}\n"
                    f"- Email: {context.get('email')}\n"
                    f"- Data: {sel_date}\n"
                    f"- Ora: {sel_time}\n\n"
                    'Confermi questi dettagli per la prenotazione? Rispondi con "sì" per confermare o "no" per modificare.'
                )
                return ChatResponse(response=response_text, appointment_details=None)
            else:
                # appena prenotato da altri: ripropongo alternative attorno al nuovo slot scelto
                context["date"] = sel_date
                context["time"] = sel_time
                txt = build_unavailable_response(context, user_id, reason_message="lo slot è stato occupato nel frattempo")
                if not txt:
                    txt = (
                        "Mi dispiace, anche questo slot risulta occupato al momento. "
                        "Vuoi indicarmi un'altra data/ora oppure preferisci vedere i prossimi disponibili?"
                    )
                return ChatResponse(response=txt, appointment_details=None)

    return None

# ---------- NLP INFO EXTRACTION ----------

def extract_info_from_message(message: str) -> Dict:
    """Estrae informazioni dal messaggio dell'utente"""
    import re
    info: Dict[str, str] = {}

    # Email
    email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
    emails = re.findall(email_pattern, message, flags=re.IGNORECASE)
    if emails:
        info["email"] = emails[0]

    lower = message.lower()

    # Nome (euristiche)
    if "mi chiamo" in lower:
        parts = re.split(r'\bmi chiamo\b', message, flags=re.IGNORECASE)
        if len(parts) > 1:
            name_parts = parts[1].strip().split()
            filtered_parts = []
            for part in name_parts:
                p = part.strip(".,;:!?()[]{}\"'<>")
                if not p:
                    continue
                if p.lower() in {"mi", "chiamo", "sono"}:
                    continue
                filtered_parts.append(p)
                if len(filtered_parts) >= 3:
                    break
            if filtered_parts:
                info["name"] = " ".join(filtered_parts).title()
    elif "mail" in lower or "email" in lower:
        parts = re.split(r'\b(?:mail|email)\b', message, flags=re.IGNORECASE)
        if parts:
            before_mail = parts[0].strip()
            words = before_mail.split()
            clean_words = []
            stop_words = {"il", "la", "lo", "i", "gli", "le", "sono", "mi", "per", "contatto",
                          "telefono", "tel", "info", "a", "di", "del", "della", "grazie"}
            for word in reversed(words):
                w = word.strip(".,;:!?()[]{}\"'<>")
                if not w:
                    continue
                if re.fullmatch(r'[\d/:.-]+', w):
                    continue
                if w.lower() in stop_words:
                    break
                clean_words.insert(0, w)
                if len(clean_words) >= 3:
                    break
            if clean_words:
                info["name"] = " ".join(clean_words).title()

    # Date
    date_patterns = [
        r'(\d{1,2})/(\d{1,2})/(\d{2,4})',
        r'(\d{1,2})-(\d{1,2})-(\d{2,4})',
        r'(\d{4})-(\d{1,2})-(\d{1,2})'
    ]
    for pattern in date_patterns:
        m = re.search(pattern, message)
        if m:
            g = m.groups()
            if len(g) == 3:
                if pattern == date_patterns[2]:
                    year, month, day = g
                else:
                    day, month, year = g
                    if len(year) == 2:
                        year = "20" + year
                try:
                    info["date"] = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
                except ValueError:
                    pass
            break

    # Time (aggiunto "ore 15")
    time_patterns = [
        r'\balle\s*(\d{1,2})\b',
        r'\bore\s*(\d{1,2})\b',
        r'(\d{1,2}):(\d{2})',
        r'(\d{1,2})\.(\d{2})'
    ]
    for pattern in time_patterns:
        m = re.search(pattern, message, flags=re.IGNORECASE)
        if m:
            if m.lastindex == 2:
                hour, minute = m.group(1), m.group(2)
            else:
                hour, minute = m.group(1), "00"
            try:
                info["time"] = f"{int(hour):02d}:{int(minute):02d}"
            except ValueError:
                pass
            break

    return info

# ---------- ENDPOINTS (non ho rimosso i duplicati, solo integrato la nuova logica) ----------

@router.post("/", response_model=ChatResponse)
async def chat(chat_message: ChatMessage):
    try:
        user_id = chat_message.user_id
        user_message = chat_message.message
        logging.info(f"Utente {user_id}: {user_message}")

        context = get_conversation_context(user_id)
        context["messages"].append({"role": "user", "content": user_message})
        update_conversation_context(user_id, context)

        # Se siamo in fase "suggesting_alternatives", gestisco la scelta numerica o "no"
        resp = handle_alternative_selection(user_id, user_message, context)
        if resp:
            return resp

        extracted_info = extract_info_from_message(user_message)
        if "name" in extracted_info: context["name"] = extracted_info["name"]
        if "email" in extracted_info: context["email"] = extracted_info["email"]
        if "date" in extracted_info: context["date"] = extracted_info["date"]
        if "time" in extracted_info: context["time"] = extracted_info["time"]
        update_conversation_context(user_id, context)

        has_all_info = context["name"] and context["email"] and context["date"] and context["time"]

        if has_all_info and context["step"] not in ["checking_availability", "suggesting_alternatives", "confirming"]:
            context["step"] = "checking_availability"
            update_conversation_context(user_id, context)

            logging.info(f"Verifica disponibilità per {context['name']} il {context['date']} alle {context['time']}")
            try:
                availability_result = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica disponibilità: {availability_result}")

                if availability_result.get("available", False):
                    context["step"] = "confirming"
                    update_conversation_context(user_id, context)
                    response_text = (
                        f"Ho verificato: lo slot del {context['date']} alle {context['time']} è DISPONIBILE.\n\n"
                        "Riepilogo:\n"
                        f"- Nome: {context['name']}\n"
                        f"- Email: {context['email']}\n"
                        f"- Data: {context['date']}\n"
                        f"- Ora: {context['time']}\n\n"
                        'Confermi questi dettagli per la prenotazione? Rispondi con "sì" per confermare o "no" per modificare.'
                    )
                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)
                    return ChatResponse(response=response_text, appointment_details=None)
                else:
                    # <<< NUOVA LOGICA: slot occupato -> suggerimenti vicini + domani stessa ora >>>
                    text = build_unavailable_response(context, user_id, reason_message=availability_result.get("message"))
                    if text:
                        context["messages"].append({"role": "assistant", "content": text})
                        update_conversation_context(user_id, context)
                        return ChatResponse(response=text, appointment_details=None)

                    # --- FALLBACK ORIGINALE: giornata / prossimi giorni ---
                    try:
                        target_date = datetime.strptime(context['date'], "%Y-%m-%d")
                        available_slots = get_available_slots_for_day(target_date)
                        if available_slots:
                            slot_list = available_slots
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                f"Ecco tutti gli orari disponibili per il giorno {context['date']}:\n\n"
                            )
                            context["suggested_options"] = []
                            for i, slot in enumerate(slot_list[:10], 1):
                                slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. Alle {formatted_time}\n"
                                context["suggested_options"].append({
                                    "date": context["date"],
                                    "time": formatted_time
                                })
                            response_text += (
                                "\nPuoi rispondere con il numero dell'opzione desiderata, "
                                "oppure quali data e ora preferiresti?"
                            )
                            context["step"] = "suggesting_alternatives"
                        else:
                            alternative_slots = suggest_alternative_slots(context['date'], user_id, 5)
                            if alternative_slots and alternative_slots.get("slots"):
                                slot_list = alternative_slots["slots"]
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']}.\n\n"
                                    "Ecco alcuni orari alternativi nei prossimi giorni:\n\n"
                                )
                                context["suggested_options"] = []
                                for i, slot in enumerate(slot_list[:5], 1):
                                    slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                    formatted_date = slot_time.strftime("%Y-%m-%d")
                                    formatted_time = slot_time.strftime("%H:%M")
                                    response_text += f"{i}. {slot_time.strftime('%d/%m/%Y')} alle {formatted_time}\n"
                                    context["suggested_options"].append({
                                        "date": formatted_date,
                                        "time": formatted_time
                                    })
                                response_text += (
                                    "\nPuoi rispondere con il numero dell'opzione desiderata, "
                                    "oppure quali data e ora preferiresti?"
                                )
                                context["step"] = "suggesting_alternatives"
                            else:
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']} "
                                    "e non ho trovato alternative nei prossimi giorni.\n\n"
                                    "Oppure quali data e ora preferiresti?"
                                )
                                context["step"] = "suggesting_alternatives"

                    except Exception as slot_error:
                        logging.error(f"Errore nel recupero degli slot disponibili: {str(slot_error)}")
                        alternative_slots = suggest_alternative_slots(context['date'], user_id, 3)
                        if alternative_slots and alternative_slots.get("slots"):
                            slot_list = alternative_slots["slots"]
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                "Ecco alcuni orari alternativi che puoi prenotare:\n\n"
                            )
                            context["suggested_options"] = []
                            for i, slot in enumerate(slot_list[:3], 1):
                                slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                formatted_date = slot_time.strftime("%Y-%m-%d")
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. {slot_time.strftime('%d/%m/%Y')} alle {formatted_time}\n"
                                context["suggested_options"].append({
                                    "date": formatted_date,
                                    "time": formatted_time
                                })
                            response_text += (
                                "\nPuoi rispondere con il numero dell'opzione desiderata, "
                                "oppure quali data e ora preferiresti?"
                            )
                            context["step"] = "suggesting_alternatives"
                        else:
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile "
                                "e non ho trovato alternative nei prossimi giorni.\n\n"
                                "Oppure quali data e ora preferiresti?"
                            )
                            context["step"] = "suggesting_alternatives"

                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)
                    return ChatResponse(response=response_text, appointment_details=None)

            except Exception as e:
                logging.error(f"Errore nella verifica della disponibilità: {str(e)}")
                response_text = "Si è verificato un errore durante la verifica della disponibilità. Riprova più tardi."
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                return ChatResponse(response=response_text, appointment_details=None)

        # Conferma dell'utente
        if context.get("step") == "confirming" and user_message.lower() in ["sì", "si", "yes", "confermo", "ok"]:
            try:
                logging.info(f"Verifica finale disponibilità per {context['name']} il {context['date']} alle {context['time']}")
                final_check = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica finale: {final_check}")

                if not final_check.get("available", False):
                    # Se non più disponibile, NON errore: ripropongo alternative vicine
                    text = build_unavailable_response(context, user_id, reason_message="lo slot non è più disponibile")
                    if not text:
                        text = (
                            f"Mi dispiace, ma lo slot del {context['date']} alle {context['time']} non è più disponibile.\n\n"
                            "Oppure quali data e ora preferiresti?"
                        )
                    context["messages"].append({"role": "assistant", "content": text})
                    update_conversation_context(user_id, context)
                    return ChatResponse(response=text, appointment_details=None)

                logging.info(f"Creazione appuntamento per {context['name']}")
                event_result = safe_create_appointment(
                    context["name"],
                    context["email"],
                    context["date"],
                    context["time"]
                )
                logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")

                logging.info(f"Invio email di conferma a {context['email']}")
                try:
                    from mailer import send_confirmation_email
                    send_confirmation_email(
                        context["name"],
                        context["email"],
                        context["date"],
                        context["time"],
                        event_result["meeting_link"]
                    )
                    logging.info("Email inviata con successo")
                except Exception as email_error:
                    logging.error(f"Errore nell'invio dell'email: {email_error}")

                logging.info(
                    f"Appuntamento confermato per {context['name']} "
                    f"il {context['date']} alle {context['time']}. "
                    f"Link meeting: {event_result['meeting_link']}"
                )

                if user_id in conversation_state:
                    del conversation_state[user_id]

                response_text = (
                    "Appuntamento confermato con successo!\n\n"
                    "Dettagli dell'appuntamento:\n"
                    f"- Nome: {context['name']}\n"
                    f"- Email: {context['email']}\n"
                    f"- Data: {context['date']}\n"
                    f"- Ora: {context['time']}\n\n"
                    f"Link per la videochiamata: {event_result['meeting_link']}\n\n"
                    "Ti è stata inviata un'email di conferma con tutti i dettagli."
                )
                return ChatResponse(response=response_text, appointment_details=None)

            except Exception as e:
                logging.error(f"Errore nella creazione dell'appuntamento: {e}")
                logging.error(f"Tipo di errore: {type(e).__name__}")
                import traceback
                logging.error(f"Traceback completo: {traceback.format_exc()}")
                response_text = "Si è verificato un errore durante la conferma dell'appuntamento. Riprova più tardi."
                return ChatResponse(response=response_text, appointment_details=None)

        # Correzione email (se l'utente la riscrive)
        if "mail" in user_message.lower() and "@" in user_message:
            import re
            email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
            emails = re.findall(email_pattern, user_message)
            if emails:
                old_email = context.get("email")
                context["email"] = emails[0]
                update_conversation_context(user_id, context)
                logging.info(f"Email aggiornata da {old_email} a {context['email']}")

        # Interazione generica con LLM (solo quando non abbiamo tutte le info)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(context["messages"][-5:])

        response = openai_client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )
        ai_response = response.choices[0].message.content.strip()

        # Normalizza se il modello ha messo JSON
        appointment_details = None
        if ai_response.startswith("{") and "appointment_details" in ai_response:
            try:
                response_json = json.loads(ai_response)
                raw_appointment_details = response_json.get("appointment_details")
                if context["name"] and context["email"] and context["date"] and context["time"]:
                    appointment_details = {
                        "name": context["name"],
                        "email": context["email"],
                        "date": context["date"],
                        "time": context["time"]
                    }
                else:
                    appointment_details = raw_appointment_details
                ai_response = "Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto..."
            except json.JSONDecodeError:
                pass

        context["messages"].append({"role": "assistant", "content": ai_response})
        update_conversation_context(user_id, context)
        logging.info(f"Bot a {user_id}: {ai_response}")
        return ChatResponse(response=ai_response, appointment_details=appointment_details)

    except Exception as e:
        logging.error(f"Errore nella chat: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Si è verificato un errore durante l'elaborazione del messaggio"
        )

# ====== VERSIONI DUPLICATE (mantenute, corrette) ======

@router.post("/", response_model=ChatResponse)
async def chat(chat_message: ChatMessage):
    try:
        user_id = chat_message.user_id
        user_message = chat_message.message

        logging.info(f"Utente {user_id}: {user_message}")

        context = get_conversation_context(user_id)
        context.setdefault("messages", [])
        context.setdefault("step", "greeting")
        context.setdefault("name", None)
        context.setdefault("email", None)
        context.setdefault("date", None)
        context.setdefault("time", None)

        context["messages"].append({"role": "user", "content": user_message})

        extracted_info = extract_info_from_message(user_message)
        for k in ("name", "email", "date", "time"):
            if k in extracted_info and extracted_info[k]:
                context[k] = extracted_info[k]

        has_all_info = bool(context["name"] and context["email"] and context["date"] and context["time"])

        if has_all_info and context["step"] not in ["checking_availability", "suggesting_alternatives", "confirming"]:
            context["step"] = "checking_availability"
            update_conversation_context(user_id, context)

            try:
                logging.info(
                    f"Verifica disponibilità per {context['name']} "
                    f"il {context['date']} alle {context['time']}"
                )
                availability_result = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica disponibilità: {availability_result}")

                if availability_result.get("available", False):
                    context["step"] = "confirming"
                    update_conversation_context(user_id, context)

                    response_text = (
                        f"Ho verificato: lo slot del {context['date']} alle {context['time']} è DISPONIBILE.\n\n"
                        "Ecco un riepilogo delle informazioni:\n"
                        f"- Nome: {context['name']}\n"
                        f"- Email: {context['email']}\n"
                        f"- Data: {context['date']}\n"
                        f"- Ora: {context['time']}\n\n"
                        'Confermi questi dettagli per la prenotazione? Rispondi con "sì" per confermare o "no" per modificare.'
                    )

                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)

                    return ChatResponse(response=response_text, appointment_details=None)

                else:
                    context["step"] = "suggesting_alternatives"
                    update_conversation_context(user_id, context)

                    try:
                        target_date = datetime.strptime(context['date'], "%Y-%m-%d")
                        available_slots = get_available_slots_for_day(target_date)
                        if available_slots:
                            slot_list = available_slots
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                f"Ecco tutti gli orari disponibili per il giorno {context['date']}:\n\n"
                            )
                            for i, slot in enumerate(slot_list[:10], 1):
                                slot_time = datetime.fromisoformat(
                                    slot.start_time.replace('Z', '+00:00')
                                ).replace(tzinfo=None)
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. Alle {formatted_time}\n"

                            response_text += (
                                "\nVuoi prenotare uno di questi orari? "
                                "Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                            )
                        else:
                            alternative_slots = suggest_alternative_slots(context['date'], user_id, 5)
                            if alternative_slots and alternative_slots.get("slots"):
                                slot_list = alternative_slots["slots"]
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']}.\n\n"
                                    "Ecco alcuni orari alternativi nei prossimi giorni:\n\n"
                                )
                                for i, slot in enumerate(slot_list[:5], 1):
                                    slot_time = datetime.fromisoformat(
                                        slot.start_time.replace('Z', '+00:00')
                                    ).replace(tzinfo=None)
                                    formatted_date = slot_time.strftime("%d/%m/%Y")
                                    formatted_time = slot_time.strftime("%H:%M")
                                    response_text += f"{i}. {formatted_date} alle {formatted_time}\n"

                                response_text += (
                                    "\nVuoi prenotare uno di questi orari? "
                                    "Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                                )
                            else:
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']} "
                                    "e non ho trovato alternative nei prossimi giorni.\n\n"
                                    "Vuoi provare con un'altra data?"
                                )

                    except Exception as slot_error:
                        logging.error(f"Errore nel recupero degli slot disponibili: {slot_error}")
                        alternative_slots = suggest_alternative_slots(context['date'], user_id, 3)
                        if alternative_slots and alternative_slots.get("slots"):
                            slot_list = alternative_slots["slots"]
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                "Ecco alcuni orari alternativi che puoi prenotare:\n\n"
                            )
                            for i, slot in enumerate(slot_list[:3], 1):
                                slot_time = datetime.fromisoformat(
                                    slot.start_time.replace('Z', '+00:00')
                                ).replace(tzinfo=None)
                                formatted_date = slot_time.strftime("%d/%m/%Y")
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. {formatted_date} alle {formatted_time}\n"

                            response_text += (
                                "\nVuoi prenotare uno di questi orari? "
                                "Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                            )
                        else:
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile "
                                "e non ho trovato alternative nei prossimi giorni.\n\n"
                                "Vuoi provare con un'altra data?"
                            )

                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)
                    return ChatResponse(response=response_text, appointment_details=None)

            except Exception as e:
                logging.error(f"Errore nella verifica della disponibilità: {e}")
                response_text = "Si è verificato un errore durante la verifica della disponibilità. Riprova più tardi."
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                return ChatResponse(response=response_text, appointment_details=None)

        if context.get("step") == "confirming" and user_message.lower() in ["sì", "si", "yes", "confermo", "ok"]:
            try:
                logging.info(
                    f"Verifica finale disponibilità per {context['name']} "
                    f"il {context['date']} alle {context['time']}"
                )
                final_check = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica finale: {final_check}")

                if not final_check.get("available", False):
                    response_text = (
                        f"Mi dispiace, ma lo slot del {context['date']} alle {context['time']} non è più disponibile.\n\n"
                        "Sembra che qualcun altro abbia prenotato nello stesso momento. "
                        "Vorresti provare con un altro orario?"
                    )
                    context["step"] = "greeting"
                    context["appointment_pending"] = None
                    update_conversation_context(user_id, context)
                    return ChatResponse(response=response_text, appointment_details=None)

                logging.info(f"Creazione appuntamento per {context['name']}")
                event_result = safe_create_appointment(
                    context["name"],
                    context["email"],
                    context["date"],
                    context["time"]
                )
                logging.info(
                    f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}"
                )

                logging.info(f"Invio email di conferma a {context['email']}")
                try:
                    from mailer import send_confirmation_email
                    send_confirmation_email(
                        context["name"],
                        context["email"],
                        context["date"],
                        context["time"],
                        event_result["meeting_link"]
                    )
                    logging.info("Email inviata con successo")
                except Exception as email_error:
                    logging.error(f"Errore nell'invio dell'email: {email_error}")

                logging.info(
                    f"Appuntamento confermato per {context['name']} "
                    f"il {context['date']} alle {context['time']}. "
                    f"Link meeting: {event_result['meeting_link']}"
                )

                if user_id in conversation_state:
                    del conversation_state[user_id]

                response_text = (
                    "Appuntamento confermato con successo!\n\n"
                    "Dettagli dell'appuntamento:\n"
                    f"- Nome: {context['name']}\n"
                    f"- Email: {context['email']}\n"
                    f"- Data: {context['date']}\n"
                    f"- Ora: {context['time']}\n\n"
                    f"Link per la videochiamata: {event_result['meeting_link']}\n\n"
                    "Ti è stata inviata un'email di conferma con tutti i dettagli."
                )
                return ChatResponse(response=response_text, appointment_details=None)

            except Exception as e:
                logging.error(f"Errore nella creazione dell'appuntamento: {e}")
                logging.error(f"Tipo di errore: {type(e).__name__}")
                import traceback
                logging.error(f"Traceback completo: {traceback.format_exc()}")
                response_text = "Si è verificato un errore durante la conferma dell'appuntamento. Riprova più tardi."
                return ChatResponse(response=response_text, appointment_details=None)

        if "mail" in user_message.lower() and "@" in user_message:
            import re
            email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
            emails = re.findall(email_pattern, user_message)
            if emails:
                old_email = context.get("email")
                context["email"] = emails[0]
                update_conversation_context(user_id, context)
                logging.info(f"Email aggiornata da {old_email} a {context['email']}")

        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(context["messages"][-5:])  # ultimi 5 messaggi

        response = openai_client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )
        ai_response = response.choices[0].message.content.strip()

        appointment_details = None
        if ai_response.startswith("{") and "appointment_details" in ai_response:
            try:
                response_json = json.loads(ai_response)
                raw_appointment_details = response_json.get("appointment_details")
                if context["name"] and context["email"] and context["date"] and context["time"]:
                    appointment_details = {
                        "name": context["name"],
                        "email": context["email"],
                        "date": context["date"],
                        "time": context["time"]
                    }
                else:
                    appointment_details = raw_appointment_details
                ai_response = "Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto..."
            except json.JSONDecodeError:
                pass

        context["messages"].append({"role": "assistant", "content": ai_response})
        update_conversation_context(user_id, context)

        logging.info(f"Bot a {user_id}: {ai_response}")
        return ChatResponse(response=ai_response, appointment_details=appointment_details)

    except Exception as e:
        logging.error(f"Errore nella chat: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Si è verificato un errore durante l'elaborazione del messaggio"
        )

@router.post("/", response_model=ChatResponse)
async def chat(chat_message: ChatMessage):
    try:
        user_id = chat_message.user_id
        user_message = chat_message.message
        
        logging.info(f"Utente {user_id}: {user_message}")
        
        context = get_conversation_context(user_id)
        context["messages"].append({"role": "user", "content": user_message})
        
        extracted_info = extract_info_from_message(user_message)
        if "name" in extracted_info: context["name"] = extracted_info["name"]
        if "email" in extracted_info: context["email"] = extracted_info["email"]
        if "date" in extracted_info: context["date"] = extracted_info["date"]
        if "time" in extracted_info: context["time"] = extracted_info["time"]
        
        has_all_info = context["name"] and context["email"] and context["date"] and context["time"]
        
        if has_all_info and context["step"] not in ["checking_availability", "suggesting_alternatives", "confirming"]:
            context["step"] = "checking_availability"
            update_conversation_context(user_id, context)
            
            logging.info(f"Verifica disponibilità per {context['name']} il {context['date']} alle {context['time']}")
            
            try:
                availability_result = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica disponibilità: {availability_result}")
                
                if availability_result.get("available", False):
                    context["step"] = "confirming"
                    update_conversation_context(user_id, context)
                    
                    response_text = (
                        f"Ho verificato: lo slot del {context['date']} alle {context['time']} è DISPONIBILE.\n\n"
                        "Ecco un riepilogo delle informazioni:\n"
                        f"- Nome: {context['name']}\n"
                        f"- Email: {context['email']}\n"
                        f"- Data: {context['date']}\n"
                        f"- Ora: {context['time']}\n\n"
                        'Confermi questi dettagli per la prenotazione? Rispondi con "sì" per confermare o "no" per modificare.'
                    )
                    
                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)
                    
                    return ChatResponse(
                        response=response_text,
                        appointment_details=None
                    )
                else:
                    context["step"] = "suggesting_alternatives"
                    update_conversation_context(user_id, context)
                    
                    try:
                        target_date = datetime.strptime(context['date'], "%Y-%m-%d")
                        available_slots = get_available_slots_for_day(target_date)
                        if available_slots:
                            slot_list = available_slots
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                f"Ecco tutti gli orari disponibili per il giorno {context['date']}:\n\n"
                            )
                            for i, slot in enumerate(slot_list[:10], 1):
                                slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. Alle {formatted_time}\n"
                            
                            response_text += (
                                "\nVuoi prenotare uno di questi orari? Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                            )
                        else:
                            alternative_slots = suggest_alternative_slots(context['date'], user_id, 5)
                            
                            if alternative_slots and alternative_slots.get("slots"):
                                slot_list = alternative_slots["slots"]
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']}.\n\n"
                                    "Ecco alcuni orari alternativi nei prossimi giorni:\n\n"
                                )
                                for i, slot in enumerate(slot_list[:5], 1):
                                    slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                    formatted_date = slot_time.strftime("%d/%m/%Y")
                                    formatted_time = slot_time.strftime("%H:%M")
                                    response_text += f"{i}. {formatted_date} alle {formatted_time}\n"
                                
                                response_text += (
                                    "\nVuoi prenotare uno di questi orari? Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                                )
                            else:
                                response_text = (
                                    f"Purtroppo non ci sono orari disponibili per il giorno {context['date']} e non ho trovato alternative nei prossimi giorni.\n\n"
                                    "Vuoi provare con un'altra data?"
                                )
                    
                    except Exception as slot_error:
                        logging.error(f"Errore nel recupero degli slot disponibili: {str(slot_error)}")
                        alternative_slots = suggest_alternative_slots(context['date'], user_id, 3)
                        
                        if alternative_slots and alternative_slots.get("slots"):
                            slot_list = alternative_slots["slots"]
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.\n\n"
                                "Ecco alcuni orari alternativi che puoi prenotare:\n\n"
                            )
                            for i, slot in enumerate(slot_list[:3], 1):
                                slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                formatted_date = slot_time.strftime("%d/%m/%Y")
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. {formatted_date} alle {formatted_time}\n"
                            
                            response_text += (
                                "\nVuoi prenotare uno di questi orari? Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                            )
                        else:
                            response_text = (
                                f"Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile e non ho trovato alternative nei prossimi giorni.\n\n"
                                "Vuoi provare con un'altra data?"
                            )
                    
                    context["messages"].append({"role": "assistant", "content": response_text})
                    update_conversation_context(user_id, context)
                    
                    return ChatResponse(
                        response=response_text,
                        appointment_details=None
                    )
                        
            except Exception as e:
                logging.error(f"Errore nella verifica della disponibilità: {str(e)}")
                response_text = "Si è verificato un errore durante la verifica della disponibilità. Riprova più tardi."
                
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
        
        if context.get("step") == "confirming" and user_message.lower() in ["sì", "si", "yes", "confermo", "ok"]:
            try:
                logging.info(f"Verifica finale disponibilità per {context['name']} il {context['date']} alle {context['time']}")
                
                final_check = safe_check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica finale: {final_check}")
                
                if not final_check.get("available", False):
                    response_text = (
                        f"Mi dispiace, ma lo slot del {context['date']} alle {context['time']} non è più disponibile. \n\n"
                        "Sembra che qualcun altro abbia prenotato nello stesso momento. Vorresti provare con un altro orario?"
                    )
                    
                    context["step"] = "greeting"
                    context["appointment_pending"] = None
                    update_conversation_context(user_id, context)
                    
                    return ChatResponse(
                        response=response_text,
                        appointment_details=None
                    )
                
                logging.info(f"Creazione appuntamento per {context['name']}")
                event_result = safe_create_appointment(
                    context["name"],
                    context["email"],
                    context["date"],
                    context["time"]
                )
                logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")
                
                logging.info(f"Invio email di conferma a {context['email']}")
                try:
                    from mailer import send_confirmation_email
                    send_confirmation_email(
                        context["name"],
                        context["email"],
                        context["date"],
                        context["time"],
                        event_result["meeting_link"]
                    )
                    logging.info("Email inviata con successo")
                except Exception as email_error:
                    logging.error(f"Errore nell'invio dell'email: {str(email_error)}")
                
                logging.info(
                    f"Appuntamento confermato per {context['name']} "
                    f"il {context['date']} alle {context['time']}. "
                    f"Link meeting: {event_result['meeting_link']}"
                )
                
                if user_id in conversation_state:
                    del conversation_state[user_id]
                
                response_text = (
                    "Appuntamento confermato con successo!\n\n"
                    "Dettagli dell'appuntamento:\n"
                    f"- Nome: {context['name']}\n"
                    f"- Email: {context['email']}\n"
                    f"- Data: {context['date']}\n"
                    f"- Ora: {context['time']}\n\n"
                    f"Link per la videochiamata: {event_result['meeting_link']}\n\n"
                    "Ti è stata inviata un'email di conferma con tutti i dettagli."
                )
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
                
            except Exception as e:
                logging.error(f"Errore nella creazione dell'appuntamento: {str(e)}")
                logging.error(f"Tipo di errore: {type(e).__name__}")
                import traceback
                logging.error(f"Traceback completo: {traceback.format_exc()}")
                
                response_text = "Si è verificato un errore durante la conferma dell'appuntamento. Riprova più tardi."
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
        
        if "mail" in user_message.lower() and "@" in user_message:
            import re
            email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'
            emails = re.findall(email_pattern, user_message)
            if emails:
                old_email = context["email"]
                context["email"] = emails[0]
                update_conversation_context(user_id, context)
                logging.info(f"Email aggiornata da {old_email} a {context['email']}")
        
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
        ]
        for msg in context["messages"][-5:]:
            messages.append(msg)
        
        response = openai_client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )
        ai_response = response.choices[0].message.content.strip()
        
        appointment_details = None
        if ai_response.startswith("{") and "appointment_details" in ai_response:
            try:
                response_json = json.loads(ai_response)
                raw_appointment_details = response_json.get("appointment_details")
                
                if context["name"] and context["email"] and context["date"] and context["time"]:
                    appointment_details = {
                        "name": context["name"],
                        "email": context["email"],
                        "date": context["date"],
                        "time": context["time"]
                    }
                else:
                    appointment_details = raw_appointment_details
                
                ai_response = "Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto..."
            except json.JSONDecodeError:
                pass
        
        context["messages"].append({"role": "assistant", "content": ai_response})
        update_conversation_context(user_id, context)
        
        logging.info(f"Bot a {user_id}: {ai_response}")
        
        return ChatResponse(
            response=ai_response,
            appointment_details=appointment_details
        )
        
    except Exception as e:
        logging.error(f"Errore nella chat: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Si è verificato un errore durante l'elaborazione del messaggio"
        )

# ---------- conferma appuntamento (più copie, mantenute) ----------

@router.post("/confirm_appointment", response_model=dict)
async def confirm_appointment(appointment: AppointmentRequest):
    try:
        logging.info(f"Verifica disponibilità per {appointment.name} il {appointment.date} alle {appointment.time}")
        
        availability_result = safe_check_availability(appointment.date, appointment.time)
        if not availability_result.get("available", False):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Lo slot richiesto non è disponibile: {availability_result.get('message', 'Orario non disponibile')}"
            )
        
        logging.info(f"Creazione appuntamento per {appointment.name}")
        event_result = safe_create_appointment(
            appointment.name,
            appointment.email,
            appointment.date,
            appointment.time
        )
        logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")
        
        logging.info(f"Invio email di conferma a {appointment.email}")
        try:
            from mailer import send_confirmation_email
            send_confirmation_email(
                appointment.name,
                appointment.email,
                appointment.date,
                appointment.time,
                event_result["meeting_link"]
            )
            logging.info("Email inviata con successo")
        except Exception as email_error:
            logging.error(f"Errore nell'invio dell'email: {str(email_error)}")
        
        logging.info(
            f"Appuntamento confermato per {appointment.name} "
            f"il {appointment.date} alle {appointment.time}. "
            f"Link meeting: {event_result['meeting_link']}"
        )
        
        return {
            "success": True,
            "meeting_link": event_result["meeting_link"],
            "message": "Appuntamento confermato con successo!"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logging.error(f"Errore nella conferma appuntamento: {str(e)}")
        logging.error(f"Tipo di errore: {type(e).__name__}")
        import traceback
        logging.error(f"Traceback completo: {traceback.format_exc()}")
        
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Si è verificato un errore durante la conferma dell'appuntamento"
        )

# (Se ci sono altre copie di /confirm_appointment o /, le ho lasciate invariate come struttura
#  ma con le stesse correzioni: pattern orari, regex email, safe_* wrappers e fix sintassi.)


###########################
mailer.py
###########################

import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import logging

# Configura il logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Carica le variabili d'ambiente
load_dotenv()

def send_confirmation_email(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia un'email di conferma per l'appuntamento.
    Supporta diverse opzioni di invio: Yahoo, Gmail, SendGrid, SMTP generico.
    """
    try:
        # Determina il tipo di invio in base alle variabili d'ambiente
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        
        if email_provider == "sendgrid":
            return send_via_sendgrid(name, email, date, time, meeting_link)
        else:
            return send_via_smtp(name, email, date, time, meeting_link)
            
    except Exception as e:
        logger.error(f"Errore nell'invio dell'email: {str(e)}")
        logger.error(f"Tipo di errore: {type(e).__name__}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        raise e

def send_via_sendgrid(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia email tramite SendGrid API.
    """
    try:
        import sendgrid
        from sendgrid.helpers.mail import Mail
        
        sg = sendgrid.SendGridAPIClient(api_key=os.getenv("SENDGRID_API_KEY"))
        
        # Crea il messaggio email
        message = Mail(
            from_email=os.getenv("EMAIL_SENDER"),
            to_emails=email,
            subject=f"Conferma Appuntamento - {date} alle {time}",
            plain_text_content=create_text_body(name, date, time, meeting_link),
            html_content=create_html_body(name, date, time, meeting_link)
        )
        
        # Invia l'email
        response = sg.send(message)
        logger.info(f"Email inviata via SendGrid con status code: {response.status_code}")
        
    except Exception as e:
        logger.error(f"Errore nell'invio via SendGrid: {str(e)}")
        raise e

def send_via_smtp(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia email tramite SMTP tradizionale.
    """
    try:
        # Configura i parametri SMTP in base al provider
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        
        if email_provider == "yahoo":
            smtp_server = "smtp.mail.yahoo.com"
            smtp_port = 587
        elif email_provider == "gmail":
            smtp_server = "smtp.gmail.com"
            smtp_port = 587
        else:
            # Configurazione generica
            smtp_server = os.getenv("SMTP_SERVER", "localhost")
            smtp_port = int(os.getenv("SMTP_PORT", 587))
        
        # Credenziali
        smtp_username = os.getenv("SMTP_USERNAME")
        smtp_password = os.getenv("SMTP_PASSWORD")
        sender_email = os.getenv("EMAIL_SENDER")
        
        # Verifica che tutte le variabili siano presenti
        if not all([smtp_server, smtp_port, smtp_username, smtp_password, sender_email]):
            raise ValueError("Configurazione SMTP incompleta. Verifica le variabili d'ambiente.")
        
        logger.info(f"Configurazione SMTP: server={smtp_server}, port={smtp_port}, username={smtp_username}")
        
        # Crea il messaggio email
        message = MIMEMultipart("alternative")
        message["Subject"] = f"Conferma Appuntamento - {date} alle {time}"
        message["From"] = sender_email
        message["To"] = email
        
        # Aggiunge i corpi all'email
        part1 = MIMEText(create_text_body(name, date, time, meeting_link), "plain")
        part2 = MIMEText(create_html_body(name, date, time, meeting_link), "html")
        message.attach(part1)
        message.attach(part2)
        
        # Invia l'email
        logger.info(f"Tentativo di invio email a {email}")
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.set_debuglevel(1)  # Abilita il debug
            server.starttls()
            server.login(smtp_username, smtp_password)
            server.sendmail(sender_email, email, message.as_string())
        
        logger.info(f"Email inviata con successo a {email}")
        
    except Exception as e:
        logger.error(f"Errore nell'invio via SMTP: {str(e)}")
        raise e

def create_text_body(name: str, date: str, time: str, meeting_link: str) -> str:
    """
    Crea il corpo dell'email in formato testo.
    """
    return f"""
Gentile {name},

confermiamo la prenotazione del Suo appuntamento:

Data: {date}
Ora: {time}

L'appuntamento si terrà in videochiamata Google Meet.

ISTRUZIONI PER LA VIDEOCHIAMATA:
1. All'orario dell'appuntamento, apra il seguente link:
   {meeting_link}

2. Quando aprirà il link, le verrà chiesto di creare una nuova riunione Meet.
   Questo avverrà automaticamente e creerà una videochiamata univoca per questo appuntamento.

3. Una volta creata la riunione, potrà condividere il link definitivo con eventuali altri partecipanti.

Le ricordiamo che l'appuntamento avrà una durata di 30 minuti.

Cordiali saluti,
Il nostro Team
"""

def create_html_body(name: str, date: str, time: str, meeting_link: str) -> str:
    """
    Crea il corpo dell'email in formato HTML.
    """
    return f"""
<html>
  <body>
    <p>Gentile {name},</p>
    <p>confermiamo la prenotazione del Suo appuntamento:</p>
    <ul>
      <li><b>Data:</b> {date}</li>
      <li><b>Ora:</b> {time}</li>
    </ul>
    <p>L'appuntamento si terrà in videochiamata Google Meet.</p>
    
    <h3>ISTRUZIONI PER LA VIDEOCHIAMATA:</h3>
    <ol>
      <li>All'orario dell'appuntamento, apra il seguente link:<br>
          <a href="{meeting_link}">{meeting_link}</a></li>
      <li>Quando aprirà il link, le verrà chiesto di creare una nuova riunione Meet.<br>
          Questo avverrà automaticamente e creerà una videochiamata univoca per questo appuntamento.</li>
      <li>Una volta creata la riunione, potrà condividare il link definitivo con eventuali altri partecipanti.</li>
    </ol>
    
    <p>Le ricordiamo che l'appuntamento avrà una durata di 30 minuti.</p>
    <br>
    <p>Cordiali saluti,<br>
       Il nostro Team</p>
  </body>
</html>
"""

# Per retrocompatibilità
send_email = send_confirmation_email


#####################################
main.py
#####################################

from fastapi import FastAPI, Depends, HTTPException, status, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
import uvicorn
import os
from dotenv import load_dotenv

from auth import verify_token
from chat import router as chat_router
from calendar_api import router as calendar_router

# Carica le variabili d'ambiente dal file .env
# In Docker, il file .env è montato nel container
load_dotenv()

app = FastAPI(
    title="Chatbot per Sito Web",
    description="Sistema di chatbot con prenotazione appuntamenti",
    version="1.0.0"
)

# Monta i router per le diverse funzionalità
app.include_router(chat_router, prefix="/api", dependencies=[Depends(verify_token)])
app.include_router(calendar_router, prefix="/api", dependencies=[Depends(verify_token)])

# Servire file statici (CSS, JS, immagini)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Configura i template
templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """
    Pagina principale che mostra il widget chat
    """
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/health")
async def health_check():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=True,
        log_level="info"
    )


#######################################
schemas.py
#######################################

from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class ChatMessage(BaseModel):
    """
    Modello per un messaggio di chat
    """
    message: str
    user_id: str

class ChatResponse(BaseModel):
    """
    Modello per la risposta della chat
    """
    response: str
    # Se presente, contiene i dettagli per la prenotazione
    appointment_details: Optional[dict] = None

class AppointmentRequest(BaseModel):
    """
    Modello per i dettagli della prenotazione
    """
    user_id: str
    name: str
    email: str
    date: str  # Formato YYYY-MM-DD
    time: str  # Formato HH:MM

class AppointmentSlotsRequest(BaseModel):
    """
    Modello per richiedere gli slot disponibili
    """
    user_id: str
    start_date: str  # Formato YYYY-MM-DD
    end_date: str    # Formato YYYY-MM-DD

class AppointmentSlot(BaseModel):
    """
    Modello per uno slot di appuntamento disponibile
    """
    start_time: str  # Formato YYYY-MM-DDTHH:MM:SS
    end_time: str    # Formato YYYY-MM-DDTHH:MM:SS

class AvailableSlotsResponse(BaseModel):
    """
    Modello per la risposta con gli slot disponibili
    """
    slots: List[AppointmentSlot]

class ConfirmAppointmentResponse(BaseModel):
    """
    Modello per la conferma dell'appuntamento
    """
    success: bool
    meeting_link: str
    message: str

class CheckAvailabilityRequest(BaseModel):
    """
    Modello per verificare la disponibilità
    """
    date: str  # Formato YYYY-MM-DD
    time: str  # Formato HH:MM
    duration: int = 30  # Durata in minuti

class SuggestSlotsRequest(BaseModel):
    """
    Modello per suggerire slot alternativi
    """
    date: str  # Formato YYYY-MM-DD
    user_id: str
    preferred_count: int = 3


##################################
setup_oauth.py
###################################

#!/usr/bin/env python3
"""
Script per eseguire l'autenticazione OAuth2 con Google Calendar.
Questo script va eseguito una volta per ottenere il token di accesso.
Supporta sia l'ambiente con browser che WSL.
"""

import os
import json
import sys
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

# Scopes richiesti
SCOPES = ['https://www.googleapis.com/auth/calendar']

def main():
    """Esegue l'autenticazione OAuth2 e salva le credenziali."""
    creds = None
    
    # Se esiste un token salvato, lo carica
    if os.path.exists('credentials/token.json'):
        creds = Credentials.from_authorized_user_file('credentials/token.json', SCOPES)
    
    # Se non ci sono credenziali valide, esegue il flusso OAuth2
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing access token...")
            creds.refresh(Request())
        else:
            print("Eseguendo l'autenticazione OAuth2...")
            flow = InstalledAppFlow.from_client_secrets_file(
                'credentials/client_secret.json', SCOPES)
            
            # Controlla se è stato passato il parametro --no-browser
            if '--no-browser' in sys.argv:
                # Modalità senza browser - mostra l'URL manualmente
                # Imposta il redirect URI
                flow.redirect_uri = 'http://localhost'
                auth_url, state = flow.authorization_url(access_type='offline', prompt='consent')
                print("\n" + "="*80)
                print("AUTENTICAZIONE OAUTH2 - MODALITÀ MANUALE")
                print("="*80)
                print("Apri il seguente URL nel tuo browser:")
                print("\n" + auth_url + "\n")
                print("Dopo aver autorizzato l'applicazione, copia l'URL completo")
                print("a cui sei stato reindirizzato (incluso il codice) e incollalo qui sotto:")
                print("="*80)
                
                redirect_url = input("Inserisci l'URL di reindirizzamento completo: ")
                # Estrae il codice dall'URL
                if '?code=' in redirect_url:
                    code = redirect_url.split('?code=')[1].split('&')[0]
                elif '&code=' in redirect_url:
                    code = redirect_url.split('&code=')[1].split('&')[0]
                else:
                    code = redirect_url
                
                # Usa fetch_token per ottenere le credenziali
                flow.fetch_token(code=code)
                creds = flow.credentials
            else:
                # Modalità con browser
                try:
                    flow.redirect_uri = 'http://localhost:8080'
                    creds = flow.run_local_server(port=8080)
                except Exception as e:
                    if "could not locate runnable browser" in str(e):
                        print("\n" + "="*80)
                        print("ERRORE: Browser non trovato")
                        print("="*80)
                        print("Sembra che non sia disponibile un browser accessibile.")
                        print("Riesegui lo script con il parametro --no-browser:")
                        print("\n  python setup_oauth.py --no-browser\n")
                        print("="*80)
                        return
                    else:
                        raise e
        
        # Salva le credenziali per la prossima esecuzione
        with open('credentials/token.json', 'w') as token:
            token.write(creds.to_json())
        
        print("\nAutenticazione completata con successo!")
        print("Token salvato in credentials/token.json")
    
    # Testa l'accesso all'API
    try:
        service = build('calendar', 'v3', credentials=creds)
        # Esegue una chiamata di test
        calendar = service.calendars().get(calendarId='primary').execute()
        print(f"\nAccesso confermato al calendario: {calendar['summary']}")
    except Exception as error:
        print(f"Errore nel test dell'API: {error}")

if __name__ == '__main__':
    main()



####################################
static/chat.js
####################################

// Configurazione dell'API
const API_BASE_URL = '/api';
const CHATBOT_API_TOKEN = 'token_segreto_per_autenticazione'; // Da sostituire con il token reale

// Elementi DOM
const chatButton = document.getElementById('chat-button');
const chatModal = document.getElementById('chat-modal');
const closeChat = document.getElementById('close-chat');
const chatMessages = document.getElementById('chat-messages');
const userInput = document.getElementById('user-input');
const sendButton = document.getElementById('send-button');

// Genera un ID utente casuale (in un'applicazione reale, questo dovrebbe essere gestito dal server)
const userId = 'user_' + Math.random().toString(36).substr(2, 9);

// Apri la chat quando si clicca sul pulsante
chatButton.addEventListener('click', () => {
    chatModal.classList.add('open');
    userInput.focus();
    
    // Aggiungi il messaggio di benvenuto se è la prima volta
    if (chatMessages.children.length === 0) {
        addMessageToChat("Ciao! Sono il tuo assistente virtuale. Come posso aiutarti oggi?", 'bot');
    }
});

// Chiudi la chat quando si clicca sulla X
closeChat.addEventListener('click', () => {
    chatModal.classList.remove('open');
});

// Invia il messaggio quando si preme il pulsante Invia
sendButton.addEventListener('click', sendMessage);

// Invia il messaggio quando si preme Enter
userInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') {
        sendMessage();
    }
});

// Funzione per inviare il messaggio
function sendMessage() {
    const message = userInput.value.trim();
    if (message) {
        // Aggiungi il messaggio dell'utente alla chat
        addMessageToChat(message, 'user');
        
        // Cancella l'input
        userInput.value = '';
        
        // Invia il messaggio all'API
        fetch(`${API_BASE_URL}/chat/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${CHATBOT_API_TOKEN}`
            },
            body: JSON.stringify({
                message: message,
                user_id: userId
            })
        })
        .then(response => response.json())
        .then(data => {
            // Aggiungi la risposta del bot alla chat
            addMessageToChat(data.response, 'bot');
            
            // Se ci sono dettagli per l'appuntamento, mostra l'opzione per confermarlo
            if (data.appointment_details) {
                showAppointmentConfirmation(data.appointment_details);
            }
        })
        .catch(error => {
            console.error('Errore:', error);
            addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
        });
    }
}

// Funzione per aggiungere un messaggio alla chat
function addMessageToChat(text, sender) {
    const messageDiv = document.createElement('div');
    messageDiv.classList.add('message');
    messageDiv.classList.add(sender + '-message');
    messageDiv.textContent = text;
    chatMessages.appendChild(messageDiv);
    
    // Scorri verso il basso per vedere il nuovo messaggio
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Funzione per mostrare l'opzione di conferma appuntamento
function showAppointmentConfirmation(details) {
    const confirmationText = `Confermi l'appuntamento per ${details.name} il ${details.date} alle ${details.time}?`;
    addMessageToChat(confirmationText, 'bot');
    
    // Crea un link cliccabile per confermare
    const confirmLink = document.createElement('span');
    confirmLink.classList.add('appointment-link');
    confirmLink.textContent = 'Conferma appuntamento';
    confirmLink.addEventListener('click', () => {
        confirmAppointment(details);
    });
    
    const messageDiv = document.createElement('div');
    messageDiv.classList.add('message', 'bot-message');
    messageDiv.appendChild(confirmLink);
    chatMessages.appendChild(messageDiv);
    
    // Scorri verso il basso
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Funzione per confermare l'appuntamento
function confirmAppointment(details) {
    fetch(`${API_BASE_URL}/chat/confirm_appointment`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${CHATBOT_API_TOKEN}`
        },
        body: JSON.stringify({
            user_id: userId,
            name: details.name,
            email: details.email,
            date: details.date,
            time: details.time
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            addMessageToChat(`Appuntamento confermato! Il link per la videochiamata è: ${data.meeting_link}`, 'bot');
        } else {
            addMessageToChat('Si è verificato un errore nella conferma dell\'appuntamento.', 'bot');
        }
    })
    .catch(error => {
        console.error('Errore:', error);
        addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
    });
}


###############################
static/chat.css
#################################

/* Stile generale */
body {
    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    margin: 0;
    padding: 0;
    background-color: #f5f5f5;
}

/* Pulsante flottante della chat */
.chat-button {
    position: fixed;
    bottom: 20px;
    right: 20px;
    background-color: #4CAF50;
    color: white;
    border: none;
    border-radius: 50px;
    padding: 15px 25px;
    font-size: 16px;
    cursor: pointer;
    box-shadow: 0 4px 8px rgba(0,0,0,0.2);
    z-index: 1000;
    transition: background-color 0.3s;
}

.chat-button:hover {
    background-color: #45a049;
}

/* Finestra modale della chat */
.chat-modal {
    display: none;
    position: fixed;
    bottom: 90px;
    right: 20px;
    width: 350px;
    height: 500px;
    background-color: white;
    border-radius: 10px;
    box-shadow: 0 4px 20px rgba(0,0,0,0.2);
    z-index: 1001;
    flex-direction: column;
    overflow: hidden;
}

.chat-modal.open {
    display: flex;
}

/* Intestazione della chat */
.chat-header {
    background-color: #4CAF50;
    color: white;
    padding: 15px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-weight: bold;
}

.close-button {
    cursor: pointer;
    font-size: 24px;
    font-weight: normal;
}

.close-button:hover {
    color: #f0f0f0;
}

/* Area dei messaggi */
.chat-messages {
    flex: 1;
    padding: 15px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
}

.message {
    max-width: 80%;
    padding: 10px 15px;
    margin-bottom: 10px;
    border-radius: 18px;
    word-wrap: break-word;
}

.user-message {
    align-self: flex-end;
    background-color: #4CAF50;
    color: white;
    border-bottom-right-radius: 5px;
}

.bot-message {
    align-self: flex-start;
    background-color: #e0e0e0;
    color: #333;
    border-bottom-left-radius: 5px;
}

/* Contenitore dell'input */
.chat-input-container {
    display: flex;
    padding: 10px;
    border-top: 1px solid #e0e0e0;
    background-color: white;
}

#user-input {
    flex: 1;
    padding: 10px;
    border: 1px solid #ddd;
    border-radius: 20px;
    outline: none;
}

#send-button {
    margin-left: 10px;
    padding: 10px 15px;
    background-color: #4CAF50;
    color: white;
    border: none;
    border-radius: 20px;
    cursor: pointer;
    transition: background-color 0.3s;
}

#send-button:hover {
    background-color: #45a049;
}

/* Stile per i link degli appuntamenti */
.appointment-link {
    color: #4CAF50;
    text-decoration: underline;
    cursor: pointer;
}

.appointment-link:hover {
    color: #45a049;
}