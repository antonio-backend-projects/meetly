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
