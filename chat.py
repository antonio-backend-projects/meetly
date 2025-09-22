import os
import json
import logging
from datetime import datetime
from typing import List, Dict, Optional
from dotenv import load_dotenv
from openai import OpenAI
from fastapi import APIRouter, HTTPException, status, Request
from schemas import ChatMessage, ChatResponse, AppointmentRequest
from calendar_api import (
    create_appointment, 
    check_availability,
    suggest_alternative_slots
)
from mailer import send_confirmation_email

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

# Dizionario per memorizzare lo stato della conversazione (in produzione usare Redis o database)
conversation_state = {}

# Definisci il prompt del sistema per l'assistente virtuale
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
2. Se non è disponibile, suggerisci alternative subito
3. Se è disponibile, procedi al passo successivo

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
- Verifica sempre la disponibilità PRIMA di confermare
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

def get_conversation_context(user_id: str) -> Dict:
    """Recupera il contesto della conversazione per un utente"""
    return conversation_state.get(user_id, {
        "step": "greeting",
        "name": None,
        "email": None,
        "date": None,
        "time": None,
        "messages": []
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
            "messages": []
        }
    
    conversation_state[user_id].update(updates)
    # Limita la cronologia dei messaggi a 10 per evitare problemi di memoria
    if len(conversation_state[user_id]["messages"]) > 10:
        conversation_state[user_id]["messages"] = conversation_state[user_id]["messages"][-10:]

def format_date_for_availability(date_str: str) -> str:
    """Formatta la data nel formato YYYY-MM-DD per la verifica della disponibilità"""
    try:
        # Prova diversi formati comuni
        formats = ["%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%y"]
        for fmt in formats:
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                continue
        # Se nessun formato funziona, restituisci la stringa originale
        return date_str
    except Exception:
        return date_str

@router.post("/", response_model=ChatResponse)
async def chat(chat_message: ChatMessage):
    """
    Endpoint principale per la chat con l'utente.
    Invia il messaggio a OpenAI e restituisce la risposta.
    """
    try:
        user_id = chat_message.user_id
        user_message = chat_message.message
        
        # Registra il messaggio nel log
        logging.info(f"Utente {user_id}: {user_message}")
        
        # Recupera il contesto della conversazione
        context = get_conversation_context(user_id)
        context["messages"].append({"role": "user", "content": user_message})
        
        # Aggiorna il contesto con le informazioni estratte dal messaggio
        # Questa è una semplificazione - in realtà dovresti usare NLP più avanzato
        lower_message = user_message.lower()
        
        # Estrai email se presente
        import re
        email_pattern = r'\\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Z|a-z]{2,}\\b'
        emails = re.findall(email_pattern, user_message)
        if emails and not context["email"]:
            context["email"] = emails[0]
        
        # Estrai nome se presente (semplice euristica)
        if "mi chiamo" in lower_message and not context["name"]:
            # Cerca parole dopo "mi chiamo"
            parts = lower_message.split("mi chiamo")
            if len(parts) > 1:
                # Prende le prime 2-3 parole dopo "mi chiamo"
                name_parts = parts[1].strip().split()[:3]
                # Filtra parole comuni che non fanno parte del nome
                filtered_parts = [part for part in name_parts if part not in ["mi", "chiamo", "sono"]]
                if filtered_parts:
                    context["name"] = " ".join(filtered_parts).title()
        
        # Estrai data e ora se presenti
        # Questa è una semplificazione - in produzione useresti NLP avanzato
        import re
        # Cerca pattern come "25-09-2025" o "25/09/2025" o "25 settembre 2025"
        date_patterns = [
            r'\\b(\\d{1,2})[\\/\\-](\\d{1,2})[\\/\\-](\\d{4})\\b',  # 25/09/2025 o 25-09-2025
        ]
        
        for pattern in date_patterns:
            matches = re.findall(pattern, user_message)
            if matches and not context["date"]:
                day, month, year = matches[0]
                context["date"] = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                break
        
        # Cerca orario (es. "alle 10" o "10:00")
        time_patterns = [
            r'\\balle\\s*(\\d{1,2})\\b',  # "alle 10"
            r'\\b(\\d{1,2}):(\\d{2})\\b',  # "10:30"
        ]
        
        for pattern in time_patterns:
            matches = re.findall(pattern, user_message)
            if matches and not context["time"]:
                if isinstance(matches[0], tuple):
                    if len(matches[0]) == 2:
                        hour, minute = matches[0]
                        context["time"] = f"{hour.zfill(2)}:{minute}"
                    else:
                        hour = matches[0][0]
                        context["time"] = f"{hour.zfill(2)}:00"
                else:
                    hour = matches[0]
                    context["time"] = f"{hour.zfill(2)}:00"
                break
        
        # Aggiorna il contesto
        update_conversation_context(user_id, context)
        
        # Verifica se abbiamo tutte le informazioni necessarie
        has_all_info = context["name"] and context["email"] and context["date"] and context["time"]
        
        if has_all_info and context["step"] not in ["checking_availability", "suggesting_alternatives", "confirming"]:
            # Verifica la disponibilità in tempo reale
            context["step"] = "checking_availability"
            update_conversation_context(user_id, context)
            
            # Formatta la data per la verifica
            formatted_date = format_date_for_availability(context["date"])
            
            # Verifica la disponibilità
            availability_result = check_availability(formatted_date, context["time"])
            
            if availability_result["available"]:
                # Slot disponibile, chiedi conferma
                context["step"] = "confirming"
                update_conversation_context(user_id, context)
                
                response_text = f"""Ho verificato la disponibilità e lo slot del {context['date']} alle {context['time']} è libero!

Ecco un riepilogo delle informazioni:
- Nome: {context['name']}
- Email: {context['email']}
- Data: {context['date']}
- Ora: {context['time']}

Confermi questi dettagli per la prenotazione? Rispondi con "sì" per confermare o "no" per modificare."""
                
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
            else:
                # Slot non disponibile, suggerisci alternative
                context["step"] = "suggesting_alternatives"
                update_conversation_context(user_id, context)
                
                # Suggerisci slot alternativi
                alternative_slots = suggest_alternative_slots(formatted_date, user_id, 3)
                
                if alternative_slots and alternative_slots.get("slots"):
                    slot_list = alternative_slots["slots"]
                    response_text = f"""Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.

Ecco alcuni orari alternativi che puoi prenotare:

"""
                    for i, slot in enumerate(slot_list[:3], 1):
                        slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                        formatted_date = slot_time.strftime("%d/%m/%Y")
                        formatted_time = slot_time.strftime("%H:%M")
                        response_text += f"{i}. {formatted_date} alle {formatted_time}\n"
                    
                    response_text += "\nVuoi prenotare uno di questi orari? Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."
                else:
                    response_text = f"""Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile e non ho trovato alternative nei prossimi giorni.

Vuoi provare con un'altra data?"""
                
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
        
        # Se l'utente ha confermato, crea l'appuntamento
        if context["step"] == "confirming" and lower_message in ["sì", "si", "yes", "confermo", "ok"]:
            # Crea l'appuntamento
            try:
                event_result = create_appointment(
                    context["name"],
                    context["email"],
                    context["date"],
                    context["time"]
                )
                
                # Invia email di conferma
                try:
                    send_confirmation_email(
                        context["name"],
                        context["email"],
                        context["date"],
                        context["time"],
                        event_result["meeting_link"]
                    )
                except Exception as email_error:
                    logging.error(f"Errore nell'invio dell'email: {str(email_error)}")
                
                # Resetta il contesto per una nuova conversazione
                if user_id in conversation_state:
                    del conversation_state[user_id]
                
                response_text = f"""Appuntamento confermato con successo!

Dettagli dell'appuntamento:
- Nome: {context['name']}
- Email: {context['email']}
- Data: {context['date']}
- Ora: {context['time']}

Link per la videochiamata: {event_result['meeting_link']}

Ti è stata inviata un'email di conferma con tutti i dettagli."""
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
                
            except Exception as e:
                logging.error(f"Errore nella creazione dell'appuntamento: {str(e)}")
                response_text = "Si è verificato un errore durante la conferma dell'appuntamento. Riprova più tardi."
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
        
        # Se siamo alla fase di suggerimento e l'utente ha scelto uno slot
        if context["step"] == "suggesting_alternatives":
            if lower_message.isdigit():
                slot_index = int(lower_message) - 1
                alternative_slots = suggest_alternative_slots(context["date"], user_id, 3)
                if alternative_slots and alternative_slots.get("slots") and slot_index < len(alternative_slots["slots"]):
                    # Aggiorna data e ora con lo slot selezionato
                    selected_slot = alternative_slots["slots"][slot_index]
                    slot_time = datetime.fromisoformat(selected_slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                    context["date"] = slot_time.strftime("%Y-%m-%d")
                    context["time"] = slot_time.strftime("%H:%M")
                    context["step"] = "checking_availability"
                    update_conversation_context(user_id, context)
                    
                    # Ricontrolla la disponibilità con il nuovo slot
                    return await chat(ChatMessage(user_id=user_id, message=f"conferma {context['date']} alle {context['time']}"))
        
        # Altrimenti, usa OpenAI per la risposta normale
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
        ]
        
        # Aggiungi i messaggi recenti della conversazione
        for msg in context["messages"][-5:]:  # Ultimi 5 messaggi per evitare token limit
            messages.append(msg)
        
        # Aggiungi il messaggio corrente
        messages.append({"role": "user", "content": user_message})
        
        # Chiama l'API di OpenAI
        response = openai_client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )
        
        # Estrae la risposta
        ai_response = response.choices[0].message.content.strip()
        
        # Aggiungi la risposta al contesto
        context["messages"].append({"role": "assistant", "content": ai_response})
        update_conversation_context(user_id, context)
        
        # Verifica se la risposta contiene dettagli per un appuntamento
        appointment_details = None
        if ai_response.startswith("{") and "appointment_details" in ai_response:
            try:
                # Cerca di parsare il JSON con i dettagli dell'appuntamento
                response_json = json.loads(ai_response)
                appointment_details = response_json.get("appointment_details")
                
                # Se abbiamo i dettagli, restituiamo solo il testo della risposta
                # senza il JSON
                ai_response = "Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto..."
            except json.JSONDecodeError:
                pass  # Non è un JSON valido, continuiamo normalmente
        
        # Registra la risposta nel log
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

@router.post("/confirm_appointment", response_model=dict)
async def confirm_appointment(appointment: AppointmentRequest):
    """
    Conferma un appuntamento e lo aggiunge al calendario.
    """
    try:
        # Verifica la disponibilità prima di creare l'appuntamento
        logging.info(f"Verifica disponibilità per {appointment.name} il {appointment.date} alle {appointment.time}")
        
        # Formatta la data per la verifica
        formatted_date = format_date_for_availability(appointment.date)
        
        # Verifica la disponibilità
        availability_result = check_availability(formatted_date, appointment.time)
        
        if not availability_result["available"]:
            # Slot non disponibile
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Lo slot richiesto non è disponibile: {availability_result['message']}"
            )
        
        # Crea l'appuntamento nel Google Calendar
        logging.info(f"Creazione appuntamento per {appointment.name}")
        event_result = create_appointment(
            appointment.name,
            appointment.email,
            formatted_date,
            appointment.time
        )
        logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")
        
        # Invia l'email di conferma
        logging.info(f"Invio email di conferma a {appointment.email}")
        try:
            send_confirmation_email(
                appointment.name,
                appointment.email,
                formatted_date,
                appointment.time,
                event_result["meeting_link"]
            )
            logging.info("Email inviata con successo")
        except Exception as email_error:
            logging.error(f"Errore nell'invio dell'email: {str(email_error)}")
            # Non interrompiamo l'intero processo per un errore nell'email
            # L'appuntamento è stato comunque creato con successo
        
        # Registra l'appuntamento nel log
        logging.info(f"Appuntamento confermato per {appointment.name} "
                    f"il {formatted_date} alle {appointment.time}. "
                    f"Link meeting: {event_result['meeting_link']}")
        
        return {
            "success": True,
            "meeting_link": event_result["meeting_link"],
            "message": "Appuntamento confermato con successo!"
        }
        
    except HTTPException:
        # Rilancia le eccezioni HTTP già formattate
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