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

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)
load_dotenv()

router = APIRouter(prefix="/calendar", tags=["calendar"])

CLIENT_SECRET_FILE = "credentials/client_secret.json"
CALENDAR_ID = os.getenv('GOOGLE_CALENDAR_ID')
ADDITIONAL_INVITEE_EMAIL = os.getenv('ADDITIONAL_INVITEE_EMAIL', '')
AVAILABLE_TIME_SLOTS = os.getenv('AVAILABLE_TIME_SLOTS', '')

SCOPES = ['https://www.googleapis.com/auth/calendar']

LOCAL_TZ = ZoneInfo("Europe/Rome")

def local_tz() -> ZoneInfo:
    return LOCAL_TZ

def to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=local_tz())
    return dt.astimezone(timezone.utc)

def to_rfc3339_z(dt: datetime) -> str:
    dt_utc = to_utc(dt)
    iso = dt_utc.replace(microsecond=0).isoformat()
    return iso.replace("+00:00", "Z")

def parse_time_slots(time_slots_str: str) -> Dict[int, List[tuple]]:
    if not time_slots_str:
        return {d: [(9,0,18,0)] for d in range(0,5)}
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
    return available_slots

def is_valid_email(email: str) -> bool:
    if not email:
        return False
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def get_calendar_service():
    try:
        if os.path.exists("credentials/token.json"):
            creds = Credentials.from_authorized_user_file("credentials/token.json", SCOPES)
            return build('calendar', 'v3', credentials=creds)
        else:
            logger.warning("Token OAuth2 non trovato. Esegui setup_oauth.py per ottenere i permessi.")
            return None
    except Exception as e:
        logger.error(f"Errore creazione servizio Calendar: {str(e)}")
        return None

def authenticate_oauth2():
    try:
        flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
        creds = flow.run_local_server(port=0)
        with open("credentials/token.json", "w") as token:
            token.write(creds.to_json())
        return build('calendar', 'v3', credentials=creds)
    except Exception as e:
        logger.error(f"Errore OAuth2: {str(e)}")
        raise

def is_time_in_available_slots(day_of_week: int, hour: int, minute: int) -> bool:
    available_slots = parse_time_slots(AVAILABLE_TIME_SLOTS)
    if not available_slots:
        return True
    if day_of_week not in available_slots:
        return False
    for start_hour, start_minute, end_hour, end_minute in available_slots[day_of_week]:
        starts_ok = (hour > start_hour) or (hour == start_hour and minute >= start_minute)
        ends_ok   = (hour < end_hour) or (hour == end_hour and minute < end_minute)  # <-- esclusivo
        if starts_ok and ends_ok:
            return True
    return False


def _is_busy(service, start_dt: datetime, end_dt: datetime) -> bool:
    body = {
        "timeMin": to_rfc3339_z(start_dt),
        "timeMax": to_rfc3339_z(end_dt),
        "items": [{"id": CALENDAR_ID}],
    }
    fb = service.freebusy().query(body=body).execute()
    cal = fb.get("calendars", {}).get(CALENDAR_ID, {})
    busy = cal.get("busy", [])
    return len(busy) > 0

def get_available_slots_for_day(target_date: datetime) -> List[AppointmentSlot]:
    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")

        if target_date.tzinfo is None:
            target_date = target_date.replace(tzinfo=local_tz())
        target_date_local = target_date.astimezone(local_tz())

        day_of_week = target_date_local.weekday()
        available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)

        if available_slots_config and day_of_week not in available_slots_config:
            return []

        day_windows = available_slots_config.get(day_of_week, [(9,0,18,0)])

        available_slots: List[AppointmentSlot] = []
        slot_duration = 30

        for (work_start_hour, work_start_minute, work_end_hour, work_end_minute) in day_windows:
            slot_time = target_date_local.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
            end_time  = target_date_local.replace(hour=work_end_hour,   minute=work_end_minute,   second=0, microsecond=0)

            while slot_time < end_time:
                # lo slot deve terminare entro la finestra
                slot_end_time = slot_time + timedelta(minutes=slot_duration)
                if slot_end_time <= end_time:
                    if slot_time >= datetime.now(local_tz()):
                        if not _is_busy(service, slot_time, slot_end_time):
                            available_slots.append(AppointmentSlot(
                                start_time=to_rfc3339_z(slot_time),
                                end_time=to_rfc3339_z(slot_end_time)
                            ))
                slot_time += timedelta(minutes=slot_duration)

        return available_slots

    except Exception as e:
        logger.error(f"Errore slots per {target_date}: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nel recupero degli slot disponibili: {str(e)}"
        )

def check_availability(date: str, time: str, duration: int = 30) -> dict:
    try:
        start_dt_local = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
        end_dt_local = start_dt_local + timedelta(minutes=duration)

        now_local = datetime.now(local_tz())
        if start_dt_local < now_local:
            return {"available": False, "message": "Non è possibile prenotare nel passato"}

        day_of_week = start_dt_local.weekday()
        if not is_time_in_available_slots(day_of_week, start_dt_local.hour, start_dt_local.minute):
            return {"available": False, "message": "Orario fuori dalle fasce prenotabili"}

        service = get_calendar_service()
        if not service:
            return {"available": False, "message": "Servizio Calendar non disponibile"}

        is_busy = _is_busy(service, start_dt_local, end_dt_local)
        if not is_busy:
            return {"available": True, "message": "Slot disponibile"}
        else:
            return {"available": False, "message": "Slot occupato"}

    except ValueError as ve:
        return {"available": False, "message": f"Formato data/ora non valido: {str(ve)}"}
    except Exception as e:
        return {"available": False, "message": f"Errore nella verifica: {str(e)}"}

def create_appointment(name: str, email: str, date: str, time: str) -> Dict:
    try:
        if not is_valid_email(email):
            raise ValueError(f"Indirizzo email non valido: {email}")

        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")

        start_dt_local = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=local_tz())
        end_dt_local = start_dt_local + timedelta(minutes=30)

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
            # crea Meet al momento dell'insert
            "conferenceData": {
                "createRequest": {
                    "requestId": f"meet-{datetime.now().timestamp()}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"}
                }
            },
            'reminders': {'useDefault': False, 'overrides': [
                {'method': 'email', 'minutes': 24 * 60},
                {'method': 'popup', 'minutes': 30},
            ]},
        }

        attendees = []
        if is_valid_email(email):
            attendees.append({'email': email})
        if ADDITIONAL_INVITEE_EMAIL and is_valid_email(ADDITIONAL_INVITEE_EMAIL):
            attendees.append({'email': ADDITIONAL_INVITEE_EMAIL})
        if attendees:
            event['attendees'] = attendees

        event = service.events().insert(
            calendarId=CALENDAR_ID,
            body=event,
            sendUpdates='all',
            conferenceDataVersion=1
        ).execute()

        meeting_link = event.get('hangoutLink', 'https://meet.google.com')
        event_id = event.get('id', '')

        # Aggiorna descrizione con link (facoltativo)
        service.events().patch(
            calendarId=CALENDAR_ID,
            eventId=event_id,
            body={'description': f'Appuntamento con {name} ({email})\n\nLink Meet: {meeting_link}'}
        ).execute()

        return {"event_id": event_id, "meeting_link": meeting_link}

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Errore di validazione: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nella creazione dell'appuntamento: {str(e)}"
        )

@router.post("/available_slots", response_model=AvailableSlotsResponse)
async def api_available_slots(request: AppointmentSlotsRequest):
    """
    Ritorna tutti gli slot disponibili nell'intervallo [start_date, end_date] (in Rome TZ).
    """
    try:
        start = datetime.strptime(request.start_date, "%Y-%m-%d").replace(tzinfo=local_tz())
        end   = datetime.strptime(request.end_date, "%Y-%m-%d").replace(tzinfo=local_tz())
        all_slots: List[AppointmentSlot] = []
        current = start
        while current <= end:
            all_slots.extend(get_available_slots_for_day(current))
            current += timedelta(days=1)
        return AvailableSlotsResponse(slots=all_slots)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore slots: {str(e)}")

@router.post("/check_availability")
async def check_slot_availability(request: CheckAvailabilityRequest):
    return check_availability(request.date, request.time, request.duration)

@router.post("/suggest_slots")
async def suggest_alternative_slots_endpoint(request: SuggestSlotsRequest):
    """
    Suggerimenti semplici: cerca i prossimi 10 slot disponibili da request.date
    """
    try:
        target_date_local = datetime.strptime(request.date, "%Y-%m-%d").replace(tzinfo=local_tz())
        slots = []
        day = 0
        while len(slots) < request.preferred_count and day < 30:
            slots_for_day = get_available_slots_for_day(target_date_local + timedelta(days=day))
            for s in slots_for_day:
                if len(slots) < request.preferred_count:
                    slots.append(s)
            day += 1
        return {"slots": slots}
    except Exception as e:
        return {"slots": []}

@router.post("/authenticate")
async def authenticate():
    try:
        authenticate_oauth2()
        return {"message": "Autenticazione completata con successo"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore OAuth2: {str(e)}")