#!/usr/bin/env python3
"""
Script di debug standalone per verificare la disponibilità nel calendario Google.
Questo script permette di diagnosticare i problemi con la verifica della disponibilità.
"""

import os
import json
from datetime import datetime, timedelta
from typing import List, Dict
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import logging
import re

# Configura il logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Carica le variabili d'ambiente
load_dotenv()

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
    logger.info(f"Parsing time slots string: {time_slots_str}")
    
    if not time_slots_str:
        # Default: Lun-Ven 09:00-18:00
        default_slots = {0: [(9, 0, 18, 0)], 1: [(9, 0, 18, 0)], 2: [(9, 0, 18, 0)], 3: [(9, 0, 18, 0)], 4: [(9, 0, 18, 0)]}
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
        # Verifica se l'orario è all'interno della fascia
        if (hour > start_hour or (hour == start_hour and minute >= start_minute)) and \
           (hour < end_hour or (hour == end_hour and minute <= end_minute)):
            logger.info(f"Time {hour}:{minute} is within available slot {start_hour}:{start_minute}-{end_hour}:{end_minute}")
            return True
    
    logger.info(f"Time {hour}:{minute} is not within any available slots for day {day_of_week}")
    return False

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

def check_availability(date: str, time: str, duration: int = 30) -> dict:
    """
    Verifica se uno slot specifico è disponibile nel calendario.
    Restituisce un dizionario con 'available' e 'message'.
    """
    try:
        service = get_calendar_service()
        if not service:
            return {"available": False, "message": "Servizio Calendar non disponibile"}
        
        # Combina data e ora per creare i datetime di inizio e fine
        try:
            start_datetime = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
        except ValueError:
            return {"available": False, "message": "Formato data/ora non valido"}
        
        end_datetime = start_datetime + timedelta(minutes=duration)
        
        # Verifica se l'orario è nei giorni/orari configurati
        day_of_week = start_datetime.weekday()
        logger.info(f"Checking if time {time} is in available slots for day {day_of_week}")
        
        if not is_time_in_available_slots(day_of_week, start_datetime.hour, start_datetime.minute):
            return {"available": False, "message": "L'orario richiesto non è nei giorni/orari disponibili per le prenotazioni"}
        
        # Formatta gli orari per la query
        time_min = start_datetime.isoformat() + 'Z'
        time_max = end_datetime.isoformat() + 'Z'
        
        logger.info(f"Querying calendar API for events between {time_min} and {time_max}")
        
        # Controlla se ci sono eventi nello slot
        events_result = service.events().list(
            calendarId=CALENDAR_ID,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        
        # Log dettagli degli eventi trovati
        logger.info(f"Found {len(events)} events in the time slot")
        for i, event in enumerate(events):
            event_summary = event.get('summary', 'No title')
            event_start = event.get('start', {}).get('dateTime', 'No start time')
            event_end = event.get('end', {}).get('dateTime', 'No end time')
            event_status = event.get('status', 'No status')
            logger.info(f"Event {i+1}: '{event_summary}' from {event_start} to {event_end}, status: {event_status}")
        
        # Se non ci sono eventi, lo slot è disponibile
        if len(events) == 0:
            logger.info(f"Slot available: {date} {time}")
            return {"available": True, "message": "Slot disponibile"}
        else:
            # Dettagli degli eventi che occupano lo slot
            event_summaries = [event.get('summary', 'No title') for event in events[:3]]
            logger.info(f"Slot occupied by {len(events)} events: {event_summaries}")
            return {"available": False, "message": f"Slot occupato da {len(events)} evento/i"}
        
    except Exception as e:
        logger.error(f"Errore nella verifica della disponibilità: {str(e)}")
        return {"available": False, "message": f"Errore nella verifica della disponibilità: {str(e)}"}

def get_events_on_date(date: str) -> List[Dict]:
    """
    Recupera tutti gli eventi presenti in una data specifica.
    """
    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")
        
        # Combina data per creare i datetime di inizio e fine della giornata
        start_datetime = datetime.strptime(f"{date} 00:00", "%Y-%m-%d %H:%M")
        end_datetime = datetime.strptime(f"{date} 23:59", "%Y-%m-%d %H:%M")
        
        # Formatta gli orari per la query
        time_min = start_datetime.isoformat() + 'Z'
        time_max = end_datetime.isoformat() + 'Z'
        
        logger.info(f"Querying calendar API for all events on {date} between {time_min} and {time_max}")
        
        # Controlla tutti gli eventi nella giornata
        events_result = service.events().list(
            calendarId=CALENDAR_ID,
            timeMin=time_min,
            timeMax=time_max,
            singleEvents=True,
            orderBy='startTime'
        ).execute()
        
        events = events_result.get('items', [])
        
        # Log dettagli degli eventi trovati
        logger.info(f"Found {len(events)} events on {date}")
        event_list = []
        for i, event in enumerate(events):
            event_summary = event.get('summary', 'No title')
            event_start = event.get('start', {}).get('dateTime', 'No start time')
            event_end = event.get('end', {}).get('dateTime', 'No end time')
            event_status = event.get('status', 'No status')
            event_id = event.get('id', 'No ID')
            
            logger.info(f"Event {i+1}: '{event_summary}' from {event_start} to {event_end}, status: {event_status}, ID: {event_id}")
            
            event_list.append({
                'summary': event_summary,
                'start': event_start,
                'end': event_end,
                'status': event_status,
                'id': event_id
            })
        
        return event_list
        
    except Exception as e:
        logger.error(f"Errore nel recupero degli eventi: {str(e)}")
        return []

def get_available_slots_for_day(date: str) -> List[Dict]:
    """
    Recupera tutti gli slot disponibili per una data specifica,
    rispettando le fasce orarie configurate.
    """
    try:
        service = get_calendar_service()
        if not service:
            raise Exception("Servizio Calendar non disponibile")
        
        # Converte la data in datetime
        target_date = datetime.strptime(date, "%Y-%m-%d")
        
        # Verifica se il giorno è nei giorni disponibili
        day_of_week = target_date.weekday()
        available_slots_config = parse_time_slots(AVAILABLE_TIME_SLOTS)
        
        # Se non ci sono configurazioni specifiche, usa 09:00-18:00
        if not available_slots_config:
            work_start_hour, work_start_minute = 9, 0
            work_end_hour, work_end_minute = 18, 0
            logger.info("Using default work hours: 09:00-18:00")
        else:
            # Se il giorno non è configurato, non ci sono slot disponibili
            if day_of_week not in available_slots_config:
                logger.info(f"Day {day_of_week} not configured, no available slots")
                return []
            
            # Usa la prima fascia oraria configurata per il giorno
            first_slot = available_slots_config[day_of_week][0]
            work_start_hour, work_start_minute = first_slot[0], first_slot[1]
            work_end_hour, work_end_minute = first_slot[2], first_slot[3]
            logger.info(f"Using configured work hours: {work_start_hour}:{work_start_minute}-{work_end_hour}:{work_end_minute}")
        
        # Genera gli slot orari per il giorno corrente
        slot_time = target_date.replace(hour=work_start_hour, minute=work_start_minute, second=0, microsecond=0)
        end_time = target_date.replace(hour=work_end_hour, minute=work_end_minute, second=0, microsecond=0)
        
        available_slots = []
        slot_duration = 30  # 30 minuti per slot
        
        while slot_time < end_time:
            # Verifica se lo slot è nei giorni/orari configurati
            if is_time_in_available_slots(day_of_week, slot_time.hour, slot_time.minute):
                # Verifica se lo slot è disponibile (non ci sono eventi)
                slot_end_time = slot_time + timedelta(minutes=slot_duration)
                
                # Formatta gli orari per la query
                time_min = slot_time.isoformat() + 'Z'
                time_max = slot_end_time.isoformat() + 'Z'
                
                logger.info(f"Checking slot availability: {slot_time} to {slot_end_time}")
                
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
                    available_slots.append({
                        "start_time": slot_time.isoformat(),
                        "end_time": slot_end_time.isoformat()
                    })
                    logger.info(f"Slot available: {slot_time}")
                else:
                    logger.info(f"Slot occupied by {len(events)} events: {slot_time}")
                    # Log dettagli degli eventi che occupano lo slot
                    for event in events[:3]:  # Limita a 3 eventi per evitare log troppo lunghi
                        event_summary = event.get('summary', 'No title')
                        event_start = event.get('start', {}).get('dateTime', 'No start time')
                        event_end = event.get('end', {}).get('dateTime', 'No end time')
                        logger.info(f"  Occupying event: '{event_summary}' from {event_start} to {event_end}")
            else:
                logger.info(f"Slot not in configured time slots: {slot_time}")
            
            # Passa allo slot successivo
            slot_time = slot_end_time
        
        logger.info(f"Found {len(available_slots)} available slots for {date}")
        return available_slots
        
    except Exception as e:
        logger.error(f"Errore nel recupero degli slot disponibili: {str(e)}")
        return []

def debug_availability(date: str, time: str):
    """
    Funzione di debug per verificare la disponibilità in dettaglio.
    """
    print("="*80)
    print("DEBUG DISPONIBILITÀ CALENDARIO")
    print("="*80)
    
    # 1. Mostra le configurazioni
    print(f"\n📅 CONFIGURAZIONI:")
    print(f"   Calendar ID: {CALENDAR_ID}")
    print(f"   Available Time Slots: {AVAILABLE_TIME_SLOTS}")
    
    # 2. Verifica il parsing delle fasce orarie
    print(f"\n🕒 PARSING FASCE ORARIE:")
    available_slots = parse_time_slots(AVAILABLE_TIME_SLOTS)
    print(f"   Fasce orarie configurate: {available_slots}")
    
    # 3. Converte data e ora in datetime
    print(f"\n🕒 CONVERSIONE DATA/ORA:")
    try:
        target_datetime = datetime.strptime(f"{date} {time}", "%Y-%m-%d %H:%M")
        day_of_week = target_datetime.weekday()
        print(f"   Data richiesta: {date}")
        print(f"   Ora richiesta: {time}")
        print(f"   DateTime completo: {target_datetime}")
        print(f"   Giorno della settimana: {day_of_week} ({['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom'][day_of_week]})")
    except ValueError as e:
        print(f"   ERRORE: Formato data/ora non valido - {str(e)}")
        return
    
    # 4. Verifica se l'orario è nei giorni/orari configurati
    print(f"\n🕒 VERIFICA FASCE ORARIE CONFIGURATE:")
    is_in_slots = is_time_in_available_slots(day_of_week, target_datetime.hour, target_datetime.minute)
    print(f"   Orario {time} è nei giorni/orari configurati: {'SÌ' if is_in_slots else 'NO'}")
    
    # 5. Mostra tutti gli eventi nella giornata
    print(f"\n📅 EVENTI NELLA GIORNATA ({date}):")
    events = get_events_on_date(date)
    if events:
        for i, event in enumerate(events, 1):
            print(f"   {i}. {event['summary']}")
            print(f"      Da: {event['start']}")
            print(f"      A: {event['end']}")
            print(f"      Stato: {event['status']}")
            print(f"      ID: {event['id']}")
            print()
    else:
        print("   Nessun evento trovato nella giornata")
    
    # 6. Verifica disponibilità dello slot specifico
    print(f"\n🕒 VERIFICA DISPONIBILITÀ SLOT SPECIFICO:")
    availability_result = check_availability(date, time)
    print(f"   Risultato: {availability_result}")
    
    # 7. Mostra tutti gli slot disponibili del giorno
    print(f"\n🕒 SLOT DISPONIBILI DEL GIORNO:")
    available_slots_day = get_available_slots_for_day(date)
    if available_slots_day:
        print(f"   Trovati {len(available_slots_day)} slot disponibili:")
        for i, slot in enumerate(available_slots_day[:10], 1):  # Limita a 10 slot
            slot_start = datetime.fromisoformat(slot['start_time'].replace('Z', '+00:00')).replace(tzinfo=None)
            slot_end = datetime.fromisoformat(slot['end_time'].replace('Z', '+00:00')).replace(tzinfo=None)
            formatted_start = slot_start.strftime("%H:%M")
            formatted_end = slot_end.strftime("%H:%M")
            print(f"   {i}. {formatted_start}-{formatted_end}")
    else:
        print("   Nessun slot disponibile trovato per il giorno")
    
    print("="*80)

if __name__ == "__main__":
    print("🔧 Script di Debug per la Disponibilità del Calendario")
    print("="*50)
    
    # Chiedi all'utente la data e l'ora da verificare
    date_input = input("Inserisci la data (YYYY-MM-DD): ").strip()
    time_input = input("Inserisci l'ora (HH:MM): ").strip()
    
    # Esegui il debug
    debug_availability(date_input, time_input)