from fastapi import FastAPI, Depends, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse
import os
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

from auth import verify_token
from chat import router as chat_router
from calendar_api import router as calendar_router

from admin_kb import router as admin_kb_router

load_dotenv()

app = FastAPI(
    title="Chatbot per Sito Web",
    description="Chatbot con prenotazione appuntamenti e supporto clienti (LangChain + LangGraph)",
    version="2.0.0"
)

# CORS (se il widget sta su stesso dominio puoi restringere)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # restringere in prod
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Router: se PUBLIC_FRONTEND=true niente verify_token per il widget pubblico
allow_public = os.getenv("PUBLIC_FRONTEND", "false").lower() == "true"
deps = [] if allow_public else [Depends(verify_token)]

app.include_router(chat_router, prefix="/api", dependencies=deps)
app.include_router(calendar_router, prefix="/api", dependencies=deps)

# Admin (sempre protetto da Basic nel router stesso)
app.include_router(admin_kb_router)

app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/health")
async def health_check():
    return {"status": "ok"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=int(os.getenv("PORT", 8000)),
        reload=True,
        log_level="info"
    )