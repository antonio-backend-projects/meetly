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

def extract_info_from_message(message: str) -> Dict:
    """Estrae informazioni dal messaggio dell'utente"""
    info = {}
    
    # Estrai email
    import re
    email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
    emails = re.findall(email_pattern, message)
    if emails:
        info["email"] = emails[0]
    
    # Estrai nome (semplice euristica)
    if "mi chiamo" in message.lower():
        parts = message.lower().split("mi chiamo")
        if len(parts) > 1:
            name_parts = parts[1].strip().split()[:3]
            filtered_parts = [part for part in name_parts if part not in ["mi", "chiamo", "sono"]]
            if filtered_parts:
                info["name"] = " ".join(filtered_parts).title()
    
    # Estrai data (formati comuni)
    date_patterns = [
        r'(\d{1,2})[/](\d{1,2})[/](\d{4})',  # 28/09/2025
        r'(\d{1,2})-(\d{1,2})-(\d{4})',     # 28-09-2025
        r'(\d{4})-(\d{1,2})-(\d{1,2})'      # 2025-09-28
    ]
    
    for pattern in date_patterns:
        matches = re.findall(pattern, message)
        if matches:
            if len(matches[0]) == 3:
                if "-" in message or "/" in message:
                    day, month, year = matches[0]
                    info["date"] = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                else:
                    year, month, day = matches[0]
                    info["date"] = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            break
    
    # Estrai orario
    time_patterns = [
        r'alle\s*(\d{1,2})',      # "alle 22"
        r'(\d{1,2}):(\d{2})',     # "22:00"
        r'(\d{1,2}).(\d{2})'      # "22.00"
    ]
    
    for pattern in time_patterns:
        matches = re.findall(pattern, message)
        if matches:
            if isinstance(matches[0], tuple) and len(matches[0]) == 2:
                hour, minute = matches[0]
                info["time"] = f"{hour.zfill(2)}:{minute}"
            elif isinstance(matches[0], str):
                hour = matches[0]
                info["time"] = f"{hour.zfill(2)}:00"
            break
    
    return info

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
        
        # Aggiungi il messaggio alla cronologia
        context["messages"].append({"role": "user", "content": user_message})
        
        # Estrai informazioni dal messaggio
        extracted_info = extract_info_from_message(user_message)
        
        # Aggiorna il contesto con le informazioni estratte
        if "name" in extracted_info:
            context["name"] = extracted_info["name"]
        if "email" in extracted_info:
            context["email"] = extracted_info["email"]
        if "date" in extracted_info:
            context["date"] = extracted_info["date"]
        if "time" in extracted_info:
            context["time"] = extracted_info["time"]
        
        # Verifica se abbiamo tutte le informazioni necessarie
        has_all_info = context["name"] and context["email"] and context["date"] and context["time"]
        
        # Se abbiamo tutte le informazioni e non siamo già nel processo di verifica
        if has_all_info and context["step"] not in ["checking_availability", "suggesting_alternatives", "confirming"]:
            # Passa alla fase di verifica della disponibilità
            context["step"] = "checking_availability"
            update_conversation_context(user_id, context)
            
            # Verifica la disponibilità
            logging.info(f"Verifica disponibilità per {context['name']} il {context['date']} alle {context['time']}")
            
            try:
                availability_result = check_availability(context['date'], context['time'])
                logging.info(f"Risultato verifica disponibilità: {availability_result}")
                
                if availability_result.get("available", False):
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
                    try:
                        alternative_slots = suggest_alternative_slots(context['date'], user_id, 3)
                        logging.info(f"Slot alternativi suggeriti: {alternative_slots}")
                        
                        if alternative_slots and alternative_slots.get("slots"):
                            slot_list = alternative_slots["slots"]
                            response_text = f"""Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.

Ecco alcuni orari alternativi che puoi prenotare:

"""
                            for i, slot in enumerate(slot_list[:3], 1):
                                slot_time = datetime.fromisoformat(slot.start_time.replace('Z', '+00:00')).replace(tzinfo=None)
                                formatted_date = slot_time.strftime("%d/%m/%Y")
                                formatted_time = slot_time.strftime("%H:%M")
                                response_text += f"{i}. {formatted_date} alle {formatted_time}"
                            
                            response_text += """
Vuoi prenotare uno di questi orari? Rispondi con il numero dell'orario desiderato o 'no' per scegliere un'altra data."""
                        else:
                            response_text = f"""Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile e non ho trovato alternative nei prossimi giorni.

Vuoi provare con un'altra data?"""
                        
                        context["messages"].append({"role": "assistant", "content": response_text})
                        update_conversation_context(user_id, context)
                        
                        return ChatResponse(
                            response=response_text,
                            appointment_details=None
                        )
                    except Exception as suggest_error:
                        logging.error(f"Errore nel suggerire slot alternativi: {str(suggest_error)}")
                        response_text = f"""Purtroppo lo slot del {context['date']} alle {context['time']} non è disponibile.

Vuoi provare con un'altra data?"""
                        
                        context["messages"].append({"role": "assistant", "content": response_text})
                        update_conversation_context(user_id, context)
                        
                        return ChatResponse(
                            response=response_text,
                            appointment_details=None
                        )
                        
            except Exception as check_error:
                logging.error(f"Errore nella verifica della disponibilità: {str(check_error)}")
                response_text = "Si è verificato un errore durante la verifica della disponibilità. Riprova più tardi."
                
                context["messages"].append({"role": "assistant", "content": response_text})
                update_conversation_context(user_id, context)
                
                return ChatResponse(
                    response=response_text,
                    appointment_details=None
                )
        
        # Se l'utente ha confermato, crea l'appuntamento
        if context["step"] == "confirming" and user_message.lower() in ["sì", "si", "yes", "confermo", "ok"]:
            try:
                # Crea l'appuntamento nel Google Calendar
                logging.info(f"Creazione appuntamento per {context['name']}")
                event_result = create_appointment(
                    context["name"],
                    context["email"],
                    context["date"],
                    context["time"]
                )
                logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")
                
                # Invia l'email di conferma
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
                    # Non interrompiamo l'intero processo per un errore nell'email
                    # L'appuntamento è stato comunque creato con successo
                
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
        
        # Altrimenti, usa OpenAI per la risposta normale
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
        ]
        
        # Aggiungi i messaggi recenti della conversazione
        for msg in context["messages"][-5:]:  # Ultimi 5 messaggi per evitare token limit
            messages.append(msg)
        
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
        
        # Verifica la disponibilità
        availability_result = check_availability(appointment.date, appointment.time)
        
        if not availability_result.get("available", False):
            # Slot non disponibile
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Lo slot richiesto non è disponibile: {availability_result.get('message', 'Orario non disponibile')}"
            )
        
        # Crea l'appuntamento nel Google Calendar
        logging.info(f"Creazione appuntamento per {appointment.name}")
        event_result = create_appointment(
            appointment.name,
            appointment.email,
            appointment.date,
            appointment.time
        )
        logging.info(f"Appuntamento creato con successo. Event ID: {event_result.get('event_id')}")
        
        # Invia l'email di conferma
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
            # Non interrompiamo l'intero processo per un errore nell'email
            # L'appuntamento è stato comunque creato con successo
        
        # Registra l'appuntamento nel log
        logging.info(f"Appuntamento confermato per {appointment.name} "
                    f"il {appointment.date} alle {appointment.time}. "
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