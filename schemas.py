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