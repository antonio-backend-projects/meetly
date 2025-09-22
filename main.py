from fastapi import FastAPI, Depends, HTTPException, status, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
import uvicorn
import os
from dotenv import load_dotenv

from auth import verify_token
from chat import router as chat_router
from calendar_api import router as calendar_router

# Carica le variabili d'ambiente dal file .env
# In Docker, il file .env è montato nel container
load_dotenv()

app = FastAPI(
    title="Chatbot per Sito Web",
    description="Sistema di chatbot con prenotazione appuntamenti",
    version="1.0.0"
)

# Monta i router per le diverse funzionalità
app.include_router(chat_router, prefix="/api", dependencies=[Depends(verify_token)])
app.include_router(calendar_router, prefix="/api", dependencies=[Depends(verify_token)])

# Servire file statici (CSS, JS, immagini)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Configura i template
templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """
    Pagina principale che mostra il widget chat
    """
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/health")
async def health_check():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=True,
        log_level="info"
    )