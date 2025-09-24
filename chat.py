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
