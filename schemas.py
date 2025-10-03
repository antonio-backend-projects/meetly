from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class ChatMessage(BaseModel):
    message: str
    user_id: str

class ChatResponse(BaseModel):
    response: str
    appointment_details: Optional[dict] = None

class AppointmentRequest(BaseModel):
    user_id: str
    name: str
    email: str
    date: str  # YYYY-MM-DD
    time: str  # HH:MM

class AppointmentSlotsRequest(BaseModel):
    user_id: str
    start_date: str  # YYYY-MM-DD
    end_date: str    # YYYY-MM-DD

class AppointmentSlot(BaseModel):
    start_time: str  # RFC3339
    end_time: str    # RFC3339

class AvailableSlotsResponse(BaseModel):
    slots: List[AppointmentSlot]

class ConfirmAppointmentResponse(BaseModel):
    success: bool
    meeting_link: str
    message: str

class CheckAvailabilityRequest(BaseModel):
    date: str
    time: str
    duration: int = 30

class SuggestSlotsRequest(BaseModel):
    date: str
    user_id: str
    preferred_count: int = 3