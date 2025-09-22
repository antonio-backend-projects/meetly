import os
import json
from datetime import datetime, timedelta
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

def parse_time_slots(time_slots_str: str) -> Dict[int, List[tuple]]:
    """
    Parsa la stringa delle fasce orarie disponibili.
    Formato: giorno:start-end,start-end;giorno:start-end
    Esempio: 0:09:00-11:00,14:00-16:00;1:09:00-11:00,14:00-16:00
    """
    if not time_slots_str:
        # Default: Lun-Ven 09:00-18:00
        return {0: [(9, 0, 18, 0)], 1: [(9, 0, 18, 0)], 2: [(9, 0, 18, 0)], 3: [(9, 0, 18, 0)], 4: [(9, 0, 18, 0)]}
    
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
    """
    Verifica che l'indirizzo email sia valido
    """
    if not email:
        return False
    
    # Pattern più permissivo per le email
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return re.match(pattern, email) is not None

def get_calendar_service():
    """
    Crea e restituisce il servizio per Google Calendar API usando OAuth2.
    """
    try:
        # Per un'applicazione server reale, dovresti avere un token di accesso salvato
        if os.path.exists("credentials/token.json"):
            creds = Credentials.from_authorized_user_file("credentials/token.json", SCOPES)
            service = build('calendar', 'v3', credentials=creds)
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
        # Esegue il flusso OAuth2
        flow = InstalledAppFlow.from_client_secrets_file(
            CLIENT_SECRET_FILE, SCOPES)
        creds = flow.run_local_server(port=0)
        
        # Salva le credenziali per la prossima esecuzione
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
        return True
    
    # Se il giorno non è configurato, non è disponibile
    if day_of_week not in available_slots:
        return False
    
    # Controlla se l'orario è in una delle fasce disponibili
    for start_hour, start_minute, end_hour, end_minute in available_slots[day_of_week]:
        # Verifica se l'orario è all'interno della fascia
        if (hour > start_hour or (hour == start_hour and minute >= start_minute)) and \
           (hour < end_hour or (hour == end_hour and minute <= end_minute)):
            return True
    
    return False

def get_available_slots(start_date: str, end_date: str, user_id: str = None) -> List[AppointmentSlot]:
    """
    Recupera gli slot disponibili per le prenotazioni nel periodo specificato,
    rispettando le fasce orarie configurate.
    """
    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")
        
        # Definisci l'orario di inizio e fine della giornata lavorativa
        slot_duration = 30   # 30 minuti per slot
        
        # Converte le date in datetime
        start_datetime = datetime.strptime(start_date, "%Y-%m-%d")
        end_datetime = datetime.strptime(end_date, "%Y-%m-%d")
        
        # Lista per contenere gli slot disponibili
        available_slots = []
        
        # Itera giorno per giorno
        current_date = start_datetime
        while current_date <= end_datetime:
            # Verifica se il giorno è nei giorni disponibili
            day_of_week = current_date.weekday()
            available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)
            
            # Se non ci sono configurazioni specifiche, usa 09:00-18:00
            if not available_slots_config:
                work_start_hour, work_start_minute = 9, 0
                work_end_hour, work_end_minute = 18, 0
            else:
                # Se il giorno non è configurato, salta
                if day_of_week not in available_slots_config:
                    current_date += timedelta(days=1)
                    continue
                
                # Usa la prima fascia oraria configurata per il giorno
                first_slot = available_slots_config[day_of_week][0]
                work_start_hour, work_start_minute = first_slot[0], first_slot[1]
                work_end_hour, work_end_minute = first_slot[2], first_slot[3]
            
            # Genera gli slot orari per il giorno corrente
            slot_time = current_date.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
            end_time = current_date.replace(hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0)
            
            while slot_time < end_time:
                # Verifica se lo slot è nei giorni/orari configurati
                if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute):
                    # Verifica se lo slot è disponibile (non ci sono eventi)
                    slot_end_time = slot_time + timedelta(minutes=slot_duration)
                    
                    # Formatta gli orari per la query
                    time_min = slot_time.isoformat() + 'Z'
                    time_max = slot_end_time.isoformat() + 'Z'
                    
                    # Controlla se ci sono eventi nello slot
                    events_result = service.events().list(
                        calendarId=CALENDAR_ID,
                        timeMin=time_min,
                        timeMax=time_max,
                        singleEvents=True,
                        orderBy='startTime'
                    ).execute()
                    
                    events = events_result.get('items', [])
                    
                    # Se non ci sono eventi, lo slot è disponibile
                    if not events:
                        available_slots.append(AppointmentSlot(
                            start_time=slot_time.isoformat(),
                            end_time=slot_end_time.isoformat()
                        ))
                
                # Passa allo slot successivo
                slot_time = slot_end_time
            
            # Passa al giorno successivo
            current_date += timedelta(days=1)
        
        return available_slots
        
    except Exception as e:
        logger.error(f"Errore nel recupero degli slot disponibili: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Errore nel recupero degli slot disponibili: {str(e)}"
        )

def check_availability(date: str, time: str, duration: int = 30) -> dict:
    """
    Verifica se uno slot specifico è disponibile.
    Restituisce un dizionario con 'available' e 'message'.
    """
    try:
        service = get_calendar_service()
        if not service:
            return {"available": False, "message": "Servizio Calendar non disponibile"}
        
        # Combina data e ora per creare i datetime
        try:
            start_datetime = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
        except ValueError:
            return {"available": False, "message": "Formato data/ora non valido"}
        
        end_datetime = start_datetime + timedelta(minutes=duration)
        
        # Verifica se l'orario è nei giorni/orari configurati
        day_of_week = start_datetime.weekday()
        if not is_time_in_available_slots(day_of_week, start_datetime.hour, start_datetime.minute):
            return {"available": False, "message": "L'orario richiesto non è nei giorni/orari disponibili per le prenotazioni"}
        
        # Formatta gli orari per la query
        time_min = start_datetime.isoformat() + 'Z'
        time_max = end_datetime.isoformat() + 'Z'
        
        # Controlla se ci sono eventi nello slot
        events_result = service.events().list(
            calendarId=CALENDAR_ID,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        
        # Se non ci sono eventi, lo slot è disponibile
        if len(events) == 0:
            return {"available": True, "message": "Slot disponibile"}
        else:
            return {"available": False, "message": "Slot occupato da un altro evento"}
        
    except Exception as e:
        logger.error(f"Errore nella verifica della disponibilità: {str(e)}")
        return {"available": False, "message": f"Errore nella verifica della disponibilità: {str(e)}"}

def suggest_alternative_slots(date: str, user_id: str = None, preferred_count: int = 3) -> dict:
    """
    Suggerisce slot alternativi vicini alla data richiesta,
    rispettando le fasce orarie configurate.
    """
    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")
        
        # Converti la data in datetime
        target_date = datetime.strptime(date, "%Y-%m-%d")
        
        # Lista per contenere gli slot suggeriti
        suggested_slots = []
        
        # Cerca slot disponibili nei 14 giorni successivi
        for day_offset in range(14):
            current_date = target_date + timedelta(days=day_offset)
            
            # Verifica se il giorno è nei giorni disponibili
            day_of_week = current_date.weekday()
            available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)
            
            # Se non ci sono configurazioni specifiche, usa 09:00-18:00
            if not available_slots_config:
                work_start_hour, work_start_minute = 9, 0
                work_end_hour, work_end_minute = 18, 0
            else:
                # Se il giorno non è configurato, salta
                if day_of_week not in available_slots_config:
                    continue
                
                # Usa la prima fascia oraria configurata per il giorno
                first_slot = available_slots_config[day_of_week][0]
                work_start_hour, work_start_minute = first_slot[0], first_slot[1]
                work_end_hour, work_end_minute = first_slot[2], first_slot[3]
            
            # Genera gli slot orari per il giorno corrente
            slot_time = current_date.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
            end_time = current_date.replace(hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0)
            
            while slot_time < end_time and len(suggested_slots) < preferred_count:
                # Verifica se lo slot è nei giorni/orari configurati
                if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute):
                    # Verifica se lo slot è disponibile
                    slot_end_time = slot_time + timedelta(minutes=30)
                    
                    # Formatta gli orari per la query
                    time_min = slot_time.isoformat() + 'Z'
                    time_max = slot_end_time.isoformat() + 'Z'
                    
                    # Controlla se ci sono eventi nello slot
                    events_result = service.events().list(
                        calendarId=CALENDAR_ID,
                        timeMin=time_min,
                        timeMax=time_max,
                        singleEvents=True,
                        orderBy='startTime'
                    ).execute()
                    
                    events = events_result.get('items', [])
                    
                    # Se non ci sono eventi, lo slot è disponibile
                    if not events:
                        suggested_slots.append(AppointmentSlot(
                            start_time=slot_time.isoformat(),
                            end_time=slot_end_time.isoformat()
                        ))
                
                # Passa allo slot successivo
                slot_time = slot_end_time
            
            # Se abbiamo abbastanza suggerimenti, usciamo
            if len(suggested_slots) >= preferred_count:
                break
        
        return {"slots": suggested_slots}
        
    except Exception as e:
        logger.error(f"Errore nel suggerire slot alternativi: {str(e)}")
        return {"slots": []}

def create_meet_link(service, event_id: str) -> str:
    """
    Crea un link Google Meet per un evento esistente.
    """
    try:
        # Aggiorna l'evento per aggiungere i dati della conferenza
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
        
        # Patch dell'evento per aggiungere i dati della conferenza
        event = service.events().patch(
            calendarId=CALENDAR_ID,
            eventId=event_id,
            body=conference_request,
            conferenceDataVersion=1
        ).execute()
        
        # Estrae il link Google Meet dall'evento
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
        # Verifica che l'email sia valida con una funzione più permissiva
        if not is_valid_email(email):
            # Tentativo di correzione dell'email se sembra valida ma fallisce la regex
            if email and "@" in email and "." in email.split("@")[-1]:
                # Email sembra valida, permettiamo il passaggio
                pass
            else:
                raise ValueError(f"Indirizzo email non valido: {email}")
        
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")
        
        # Combina data e ora per creare i datetime di inizio e fine
        start_datetime = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
        end_datetime = start_datetime + timedelta(minutes=30)  # Durata standard 30 minuti
        
        # Crea l'evento
        event = {
            'summary': f'Appuntamento con {name}',
            'location': 'Videochiamata Google Meet',
            'description': f'Appuntamento con {name} ({email})',
            'start': {
                'dateTime': start_datetime.isoformat(),
                'timeZone': 'Europe/Rome',
            },
            'end': {
                'dateTime': end_datetime.isoformat(),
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
        
        # Aggiungi gli invitati solo se l'email sembra valida
        if email and "@" in email and "." in email.split("@")[-1]:
            event['attendees'] = [
                {'email': email},
            ]
        
        # Aggiungi l'email aggiuntiva se configurata e valida
        if ADDITIONAL_INVITEE_EMAIL and "@" in ADDITIONAL_INVITEE_EMAIL and "." in ADDITIONAL_INVITEE_EMAIL.split("@")[-1]:
            if 'attendees' not in event:
                event['attendees'] = []
            event['attendees'].append({'email': ADDITIONAL_INVITEE_EMAIL})
        
        # Inserisce l'evento nel calendario
        event = service.events().insert(
            calendarId=CALENDAR_ID,
            body=event,
            sendUpdates='all'  # Invia inviti agli invitati
        ).execute()
        
        event_id = event.get('id', '')
        
        # Crea il link Meet per l'evento
        meeting_link = create_meet_link(service, event_id)
        
        # Aggiorna l'evento con il link Meet nella descrizione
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
    slots = get_available_slots(request.start_date, request.end_date, request.user_id)
    return AvailableSlotsResponse(slots=slots)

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