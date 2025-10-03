# chat.py
import os
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, List
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from openai import OpenAI
from dateutil import parser as dateparser  # usiamo dateutil per fallback robusti

from schemas import ChatMessage, ChatResponse
from calendar_api import (
    create_appointment,
    check_availability,
    get_available_slots_for_day,
    get_calendar_service,   # per verificare OAuth/token
)
from agents import run_support_agent
from db import load_state, save_state

# -------------------------------------------------
# Config & logging
# -------------------------------------------------
load_dotenv()
os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    filename='logs/chat.log',
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format='%(asctime)s - %(levelname)s - %(message)s'
)
log = logging.getLogger("chat")

LLM_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
openai_client = OpenAI()

router = APIRouter(prefix="/chat", tags=["chat"])

ROME_TZ = ZoneInfo("Europe/Rome")

SYSTEM_PROMPT = """
Sei un assistente per:
1) Prenotazioni (guida rapida, risposte brevi, una domanda alla volta).
2) Supporto clienti (risposte concise, max 2 frasi; se serve, chiedi un dettaglio).

Prenotazioni: usa/estrai nome, email, data (YYYY-MM-DD) e ora (HH:MM).
Flusso: verifica → mostra riepilogo → chiedi conferma esplicita → crea evento.
NO testi prolissi. Tono cortese e diretto.
"""

BOOKING_STATES = {"greeting", "collecting", "checking_availability", "confirming", "suggesting_alternatives"}

# -------------------------------------------------
# Disambiguazione date a prova di flip (con bias al futuro)
# -------------------------------------------------
BOOKING_FUTURE_BIAS = os.getenv("BOOKING_FUTURE_BIAS", "true").lower() == "true"
FUTURE_BIAS_WINDOW_DAYS = int(os.getenv("FUTURE_BIAS_WINDOW_DAYS", "365"))

DATE_YMD = re.compile(r'^\s*(20\d{2})-(1[0-2]|0?\d)-(3[01]|[12]?\d)\s*$')
DATE_DMY_DASH = re.compile(r'^\s*(3[01]|[12]?\d|0?\d)-(1[0-2]|0?\d)-(20\d{2})\s*$')
DATE_DMY_SLASH = re.compile(r'^\s*(3[01]|[12]?\d|0?\d)/(1[0-2]|0?\d)/(20\d{2})\s*$')

def _now_rome() -> datetime:
    return datetime.now(tz=ROME_TZ)

def _try_date(y: int, m: int, d: int) -> Optional[datetime]:
    try:
        return datetime(y, m, d, tzinfo=ROME_TZ)
    except Exception:
        return None

def _prefer_future_if_ambiguous(c1: Optional[datetime], c2: Optional[datetime]) -> Optional[datetime]:
    """Se entrambe valide e bias attivo, preferisce la data futura entro N giorni; altrimenti la prima valida."""
    if not BOOKING_FUTURE_BIAS:
        return c1 or c2
    now = _now_rome()
    end = now + timedelta(days=FUTURE_BIAS_WINDOW_DAYS)
    picks = []
    for c in (c1, c2):
        if c and now.date() <= c.date() <= end.date():
            picks.append(c)
    if len(picks) == 1:
        return picks[0]
    return c1 or c2

def canonicalize_date(s: str) -> Optional[str]:
    """Restituisce 'YYYY-MM-DD' da input molto vario. Prova pattern forti, poi 2 interpretazioni e applica bias futuro."""
    if not s:
        return None
    s = s.strip()

    # pattern forti e non ambigui
    m = DATE_YMD.match(s)
    if m:
        y, mo, d = map(int, m.groups())
        dt = _try_date(y, mo, d)
        return dt.strftime("%Y-%m-%d") if dt else None

    m = DATE_DMY_DASH.match(s)
    if m:
        d, mo, y = map(int, m.groups())
        dt = _try_date(y, mo, d)
        return dt.strftime("%Y-%m-%d") if dt else None

    m = DATE_DMY_SLASH.match(s)
    if m:
        d, mo, y = map(int, m.groups())
        dt = _try_date(y, mo, d)
        return dt.strftime("%Y-%m-%d") if dt else None

    # fallback: prova entrambe le interpretazioni con dateutil (dayfirst True/False) e applica bias futuro
    try:
        d1 = dateparser.parse(s, dayfirst=True, fuzzy=True)
        d2 = dateparser.parse(s, dayfirst=False, fuzzy=True)
        # normalizza a sola data in Rome TZ
        c1 = datetime(d1.year, d1.month, d1.day, tzinfo=ROME_TZ) if d1 else None
        c2 = datetime(d2.year, d2.month, d2.day, tzinfo=ROME_TZ) if d2 else None
        pick = _prefer_future_if_ambiguous(c1, c2)
        return pick.strftime("%Y-%m-%d") if pick else None
    except Exception:
        pass

    # ultimissimo tentativo per stringhe tipo 2025-7-3
    try:
        if re.match(r'^\s*\d{4}-\d{1,2}-\d{1,2}\s*$', s):
            d = datetime.strptime(s, "%Y-%m-%d").date()
            return d.strftime("%Y-%m-%d")
    except Exception:
        pass

    return None

def canonicalize_time(s: str) -> Optional[str]:
    """Restituisce 'HH:MM' da input vario (ore 11, alle 11, 11, 11:30, 11.30, ecc.)."""
    if not s:
        return None
    s = s.strip().lower().replace('.', ':')
    m = re.match(r'^\s*(\d{1,2})(?::(\d{2}))?\s*$', s)
    if not m:
        m = re.search(r'(?:alle|ore)\s*(\d{1,2})(?::(\d{2}))?', s)
    if m:
        h = int(m.group(1)); mi = int(m.group(2) or 0)
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h:02d}:{mi:02d}"
    try:
        t = dateparser.parse(s, fuzzy=True).time()
        return f"{t.hour:02d}:{t.minute:02d}"
    except Exception:
        return None

# -------------------------------------------------
# Estrazione info ibrida (regex forti + LLM per riempire i buchi)
# -------------------------------------------------
def _norm_name(raw: str) -> Optional[str]:
    raw = (raw or "").strip()
    if not raw:
        return None
    junk = {
        "nome", "name", "mi", "chiamo", "sono",
        "sig.", "sig", "sig.ra", "sig.na", "mr", "mrs",
        "email", "mail", "e-mail", "la", "mia", "il"
    }
    toks = [t.strip(".,;:!?()[]{}\"'<>") for t in raw.split() if t.strip()]
    toks = [t for t in toks if t.lower() not in junk]
    if not toks:
        return None
    return " ".join(toks[:3]).title()

def extract_info_from_message(message: str) -> Dict:
    info: Dict[str, str] = {}
    msg = (message or "").strip()

    # email (deterministico)
    m = re.search(r'\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b', msg)
    if m:
        info["email"] = m.group(0).lower()

    # nome (pattern semplice “mi chiamo/sono/nome/name ...”)
    m = re.search(r'\b(?:mi chiamo|sono|nome|name)\b[:\-]?\s*([^\n\r,;.]+)', msg, flags=re.IGNORECASE)
    if m:
        nm = _norm_name(m.group(1))
        if nm:
            info["name"] = nm

    # data (pattern forti)
    strict_date = None
    md = re.search(r'\b(20\d{2})-(1[0-2]|0?\d)-(3[01]|[12]?\d)\b', msg)
    if md:
        y, mo, d = md.groups()
        strict_date = f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    if not strict_date:
        md = re.search(r'\b(3[01]|[12]?\d|0?\d)[\-\.](1[0-2]|0?\d)[\-\.](\d{4})\b', msg)
        if md:
            d, mo, y = md.groups()
            strict_date = f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    if not strict_date:
        md = re.search(r'\b(3[01]|[12]?\d|0?\d)/(1[0-2]|0?\d)/(\d{4})\b', msg)
        if md:
            d, mo, y = md.groups()
            strict_date = f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    if strict_date:
        info["date"] = strict_date

    # ora (pattern comuni)
    mt = re.search(r'\b(?:ore|alle)\s*(\d{1,2})(?:[:\.](\d{2}))?\b', msg, flags=re.IGNORECASE)
    if not mt:
        mt = re.search(r'\b(\d{1,2})[:\.](\d{2})\b', msg)
    if mt:
        h = int(mt.group(1)); mi = int(mt.group(2) or 0)
        if 0 <= h <= 23 and 0 <= mi <= 59:
            info["time"] = f"{h:02d}:{mi:02d}"

    # LLM per completare eventuali campi mancanti (non sovrascrive campi già trovati con regex forti)
    try:
        r = openai_client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system",
                 "content": "Estrai {name,email,date,time} dal testo italiano. "
                            "Rispondi SOLO JSON: {\"name\":\"\",\"email\":\"\",\"date\":\"\",\"time\":\"\"}."},
                {"role": "user", "content": msg}
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
            max_tokens=120
        )
        payload = json.loads((r.choices[0].message.content or "{}").strip() or "{}")
    except Exception:
        payload = {}

    # email
    if "email" not in info and (payload.get("email") or "").strip():
        e = payload["email"].strip()
        if re.fullmatch(r'[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}', e, flags=re.IGNORECASE):
            info["email"] = e.lower()

    # name
    if "name" not in info and (payload.get("name") or "").strip():
        nm = _norm_name(payload["name"])
        if nm:
            info["name"] = nm

    # date
    if "date" not in info and (payload.get("date") or "").strip():
        cand = canonicalize_date(payload["date"])
        if cand:
            info["date"] = cand

    # time
    if "time" not in info and (payload.get("time") or "").strip():
        tt = canonicalize_time(payload["time"])
        if tt:
            info["time"] = tt

    return info

# -------------------------------------------------
# Intent router per capire se l’utente vuole prenotare
# -------------------------------------------------
def is_booking_like(message: str, extracted: Dict) -> bool:
    t = (message or "").lower()
    kw = ("prenot", "appunt", "meeting", "incontra", "calend", "call", "riunione")
    if any(k in t for k in kw):
        return True
    if any(k in extracted for k in ("email", "date", "time", "name")):
        return True
    return False

def wants_next_slots(message: str) -> bool:
    t = (message or "").strip().lower()
    return any(p in t for p in [
        "prossimi disponibili", "prossime disponibil", "prossimi slot", "prossime opzioni",
        "alternative", "altri orari", "i prossimi", "prossimi orari", "prossime fasce"
    ])

# -------------------------------------------------
# Stato conversazione
# -------------------------------------------------
def get_context(user_id: str) -> Dict:
    state = load_state(user_id) or {}
    if not state:
        state = {
            "step": "greeting",
            "name": None,
            "email": None,
            "date": None,
            "time": None,
            "messages": [],
            "suggested_options": []
        }
    return state

def update_context(user_id: str, ctx: Dict):
    if len(ctx.get("messages", [])) > 12:
        ctx["messages"] = ctx["messages"][-12:]
    save_state(user_id, ctx, ttl_sec=7200)

# -------------------------------------------------
# Helpers slot alternativi
# -------------------------------------------------
def suggest_next_free_slots(start_date_str: Optional[str], preferred_count: int = 6) -> List[Dict]:
    """Ritorna i prossimi slot liberi scorrendo max 30 giorni. Se Calendar non è disponibile, []."""
    if not get_calendar_service():
        log.info("Calendar service NON disponibile in suggest_next_free_slots()")
        return []

    try:
        base = datetime.strptime(start_date_str, "%Y-%m-%d").date() if start_date_str else _now_rome().date()
    except Exception:
        base = _now_rome().date()

    results: List[Dict] = []
    day = 0
    while len(results) < preferred_count and day < 30:
        target_dt = datetime.combine(base + timedelta(days=day), datetime.min.time()).replace(tzinfo=ROME_TZ)
        try:
            day_slots = get_available_slots_for_day(target_dt)
        except Exception:
            day_slots = []
        for s in day_slots:
            if len(results) >= preferred_count:
                break
            # s.start_time è ISO UTC con 'Z'
            st = datetime.fromisoformat(s.start_time.replace('Z', '+00:00')).astimezone(ROME_TZ)
            results.append({"date": st.strftime("%Y-%m-%d"), "time": st.strftime("%H:%M")})
        day += 1
    return results

def find_nearby_free_slots(date_str: str, time_str: str, max_count: int = 6):
    results = []
    try:
        base = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M").replace(tzinfo=ROME_TZ)
    except Exception:
        return results

    def try_add(dt: datetime):
        d = dt.strftime("%Y-%m-%d")
        t = dt.strftime("%H:%M")
        chk = check_availability(d, t)
        if chk.get("available") and not any(x["date"] == d and x["time"] == t for x in results):
            results.append({"date": d, "time": t})

    for minutes in (-60, -30, 30, 60):
        cand = base + timedelta(minutes=minutes)
        if cand.date() == base.date():
            try_add(cand)
        if len(results) >= max_count:
            break
    return results[:max_count]

# -------------------------------------------------
# Endpoint principale
# -------------------------------------------------
@router.post("/", response_model=ChatResponse)
async def chat(chat_message: ChatMessage):
    try:
        user_id = chat_message.user_id
        user_message = (chat_message.message or "").strip()

        ctx = get_context(user_id)
        ctx["messages"].append({"role": "user", "content": user_message})
        update_context(user_id, ctx)

        # Estrai segnali dal messaggio
        extracted = extract_info_from_message(user_message)

        # Router: support vs booking (se non siamo già nel flusso booking)
        in_booking_flow = ctx.get("step") in BOOKING_STATES and (
            ctx.get("name") or ctx.get("email") or ctx.get("date") or ctx.get("time")
        )
        if not in_booking_flow and not is_booking_like(user_message, extracted):
            support_resp = run_support_agent(user_id, user_message)
            if support_resp is not None:
                ctx["messages"].append({"role": "assistant", "content": support_resp})
                update_context(user_id, ctx)
                return ChatResponse(response=support_resp, appointment_details=None)

        # -------- BOOKING FLOW --------
        # Aggiorna il contesto con quanto trovato ORA (senza perdere dati già presenti)
        for k in ("name", "email", "date", "time"):
            if extracted.get(k):
                ctx[k] = extracted[k]

        # Normalizzazione robusta (con log diagnostico)
        raw_date = ctx.get("date")
        raw_time = ctx.get("time")
        norm_date = canonicalize_date(raw_date) if raw_date else None
        norm_time = canonicalize_time(raw_time) if raw_time else None
        if norm_date:
            ctx["date"] = norm_date
        if norm_time:
            ctx["time"] = norm_time
        log.info(f"chat:[booking] normalized date/time -> date={ctx.get('date')} time={ctx.get('time')} (raw_date={raw_date}, raw_time={raw_time})")

        has_all = all(ctx.get(k) for k in ("name", "email", "date", "time"))
        if not has_all and ctx["step"] == "greeting":
            ctx["step"] = "collecting"
        update_context(user_id, ctx)

        # Richiesta “prossimi disponibili”
        if wants_next_slots(user_message):
            if not get_calendar_service():
                return ChatResponse(
                    response="Servizio Calendar non disponibile. Esegui l’autenticazione OAuth (/api/calendar/authenticate) e riprova.",
                    appointment_details=None
                )
            opts = suggest_next_free_slots(ctx.get("date"), preferred_count=8)
            if opts:
                ctx["suggested_options"] = opts
                ctx["step"] = "suggesting_alternatives"
                update_context(user_id, ctx)
                lines = ["Ecco i prossimi slot liberi:"]
                for i, o in enumerate(opts, 1):
                    lines.append(f"{i}. {o['date']} alle {o['time']}")
                lines.append("\nRispondi con il numero, oppure indica una nuova data/ora.")
                return ChatResponse(response="\n".join(lines), appointment_details=None)
            else:
                return ChatResponse(response="Non trovo slot liberi a breve. Vuoi indicare un’altra data/ora?", appointment_details=None)

        # In “suggesting_alternatives”: accetta numero o nuova data/ora
        if ctx.get("step") == "suggesting_alternatives":
            if extracted.get("time") or (extracted.get("date") and extracted.get("time")):
                d = extracted.get("date") or ctx.get("date")
                t = extracted.get("time")
                if d and t:
                    chk = check_availability(d, t)
                    log.info(f"chat:[booking] user picked explicit slot {d} {t} -> {chk}")
                    if chk.get("available"):
                        ctx["date"] = d
                        ctx["time"] = t
                        ctx["step"] = "confirming"
                        update_context(user_id, ctx)
                        text = (f"Ok. Riepilogo:\n- Nome: {ctx.get('name')}\n- Email: {ctx.get('email')}\n"
                                f"- Data: {d}\n- Ora: {t}\nConfermi? (sì/no)")
                        return ChatResponse(response=text, appointment_details=None)
                    else:
                        msg = chk.get("message") or "Slot non disponibile"
                        return ChatResponse(response=f"{msg}. Vuoi altre alternative?", appointment_details=None)

            m = re.fullmatch(r"\s*(\d{1,2})\s*", user_message)
            if m:
                idx = int(m.group(1)) - 1
                opts = ctx.get("suggested_options", [])
                if 0 <= idx < len(opts):
                    sel = opts[idx]
                    d, t = sel["date"], sel["time"]
                    chk = check_availability(d, t)
                    log.info(f"chat:[booking] pick option {idx+1} -> {d} {t} -> {chk}")
                    if chk.get("available"):
                        ctx["date"] = d
                        ctx["time"] = t
                        ctx["step"] = "confirming"
                        update_context(user_id, ctx)
                        text = (f"Perfetto. Riepilogo:\n- Nome: {ctx.get('name')}\n- Email: {ctx.get('email')}\n"
                                f"- Data: {d}\n- Ora: {t}\nConfermi? (sì/no)")
                        return ChatResponse(response=text, appointment_details=None)
                    else:
                        msg = chk.get("message") or "Slot non disponibile"
                        return ChatResponse(response=f"{msg}. Vuoi che te ne proponga altri?", appointment_details=None)

            # ripeti opzioni
            opts = ctx.get("suggested_options", [])
            if opts:
                lines = ["Scegli uno slot tra questi:"]
                for i, o in enumerate(opts, 1):
                    lines.append(f"{i}. {o['date']} alle {o['time']}")
                lines.append("\nRispondi con il numero, oppure indica una nuova data/ora.")
                return ChatResponse(response="\n".join(lines), appointment_details=None)

        # Se abbiamo tutti i dati → verifica disponibilità
        has_all = all(ctx.get(k) for k in ("name", "email", "date", "time"))
        if has_all and ctx["step"] not in ["checking_availability", "confirming"]:
            if not get_calendar_service():
                return ChatResponse(
                    response="Servizio Calendar non disponibile. Esegui l’autenticazione OAuth (/api/calendar/authenticate) e riprova.",
                    appointment_details=None
                )

            ctx["step"] = "checking_availability"
            update_context(user_id, ctx)

            log.info(f"chat:[booking] check_availability {ctx['date']} {ctx['time']}")
            avail = check_availability(ctx["date"], ctx["time"])
            log.info(f"chat:[booking] check_availability result -> {avail}")

            if avail.get("available"):
                ctx["step"] = "confirming"
                update_context(user_id, ctx)
                response_text = (
                    f"Slot OK.\n- Nome: {ctx['name']}\n- Email: {ctx['email']}\n"
                    f"- Data: {ctx['date']}\n- Ora: {ctx['time']}\nConfermi? (sì/no)"
                )
                ctx["messages"].append({"role": "assistant", "content": response_text})
                update_context(user_id, ctx)
                return ChatResponse(response=response_text, appointment_details=None)
            else:
                reason = avail.get("message") or "Slot non disponibile"
                nearby = find_nearby_free_slots(ctx["date"], ctx["time"], max_count=6)
                opts: List[Dict] = []
                if nearby:
                    opts = nearby
                    text_lines = [f"{reason}. Alternative vicine:"]
                    for i, opt in enumerate(nearby, 1):
                        text_lines.append(f"{i}. {opt['date']} alle {opt['time']}")
                    text_lines.append("\nRispondi con il numero o scrivi 'prossimi disponibili' per altre opzioni.")
                    text = "\n".join(text_lines)
                else:
                    if not get_calendar_service():
                        return ChatResponse(
                            response="Servizio Calendar non disponibile. Esegui l’autenticazione OAuth e riprova.",
                            appointment_details=None
                        )
                    opts = suggest_next_free_slots(ctx.get("date"), preferred_count=8)
                    if opts:
                        lines = [f"{reason}. Ecco i prossimi disponibili:"]
                        for i, o in enumerate(opts, 1):
                            lines.append(f"{i}. {o['date']} alle {o['time']}")
                        lines.append("\nRispondi con il numero o indica una nuova data/ora.")
                        text = "\n".join(lines)
                    else:
                        text = f"{reason}. Vuoi indicare un’altra data/ora?"

                ctx["suggested_options"] = opts
                ctx["step"] = "suggesting_alternatives"
                ctx["messages"].append({"role": "assistant", "content": text})
                update_context(user_id, ctx)
                return ChatResponse(response=text, appointment_details=None)

        # Conferma finale e creazione evento
        if ctx.get("step") == "confirming" and user_message.lower() in ["sì", "si", "yes", "confermo", "ok", "va bene", "vai", "procedi"]:
            if not get_calendar_service():
                return ChatResponse(
                    response="Servizio Calendar non disponibile. Esegui l’autenticazione OAuth (/api/calendar/authenticate) e riprova.",
                    appointment_details=None
                )

            final = check_availability(ctx["date"], ctx["time"])
            log.info(f"chat:[booking] final check {ctx['date']} {ctx['time']} -> {final}")
            if not final.get("available"):
                text = (f"{final.get('message','Slot non disponibile')}. Vuoi vedere i prossimi disponibili?")
                ctx["messages"].append({"role": "assistant", "content": text})
                ctx["step"] = "suggesting_alternatives"
                ctx["suggested_options"] = suggest_next_free_slots(ctx.get("date"), preferred_count=8) if get_calendar_service() else []
                update_context(user_id, ctx)
                return ChatResponse(response=text, appointment_details=None)

            event = create_appointment(ctx["name"], ctx["email"], ctx["date"], ctx["time"])
            response_text = (
                "Appuntamento confermato! 🎉\n"
                f"Link Meet: {event['meeting_link']}\n"
                "Riceverai un’email di conferma."
            )
            save_state(user_id, {}, ttl_sec=10)  # reset conversazione
            return ChatResponse(response=response_text, appointment_details=None)

        # Se mancano ancora dati → domanda mirata (brevi)
        need = [k for k in ("name", "email", "date", "time") if not ctx.get(k)]
        if need:
            labels = {"name": "Nome", "email": "Email", "date": "Data (YYYY-MM-DD)", "time": "Ora (HH:MM)"}
            missing = ", ".join(labels[k] for k in need)
            return ChatResponse(response=f"Mi serve ancora: {missing}.", appointment_details=None)

        # Cortesia finale (non prolissa)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(ctx["messages"][-4:])
        response = openai_client.chat.completions.create(
            model=LLM_MODEL,
            messages=messages,
            temperature=0.3,
            max_tokens=140
        )
        ai_response = (response.choices[0].message.content or "").strip()
        if len(ai_response) > 360:
            ai_response = ai_response[:360].rsplit(" ", 1)[0] + "…"
        ctx["messages"].append({"role": "assistant", "content": ai_response})
        update_context(user_id, ctx)
        return ChatResponse(response=ai_response, appointment_details=None)

    except Exception as e:
        log.error(f"Errore chat: {e}")
        raise HTTPException(status_code=500, detail="Errore durante l'elaborazione del messaggio")
