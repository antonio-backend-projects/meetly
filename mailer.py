import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import logging

# Configura il logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Carica le variabili d'ambiente
load_dotenv()

def send_confirmation_email(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia un'email di conferma per l'appuntamento.
    Supporta diverse opzioni di invio: Yahoo, Gmail, SendGrid, SMTP generico.
    """
    try:
        # Determina il tipo di invio in base alle variabili d'ambiente
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        
        if email_provider == "sendgrid":
            return send_via_sendgrid(name, email, date, time, meeting_link)
        else:
            return send_via_smtp(name, email, date, time, meeting_link)
            
    except Exception as e:
        logger.error(f"Errore nell'invio dell'email: {str(e)}")
        logger.error(f"Tipo di errore: {type(e).__name__}")
        import traceback
        logger.error(f"Traceback: {traceback.format_exc()}")
        raise e

def send_via_sendgrid(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia email tramite SendGrid API.
    """
    try:
        import sendgrid
        from sendgrid.helpers.mail import Mail
        
        sg = sendgrid.SendGridAPIClient(api_key=os.getenv("SENDGRID_API_KEY"))
        
        # Crea il messaggio email
        message = Mail(
            from_email=os.getenv("EMAIL_SENDER"),
            to_emails=email,
            subject=f"Conferma Appuntamento - {date} alle {time}",
            plain_text_content=create_text_body(name, date, time, meeting_link),
            html_content=create_html_body(name, date, time, meeting_link)
        )
        
        # Invia l'email
        response = sg.send(message)
        logger.info(f"Email inviata via SendGrid con status code: {response.status_code}")
        
    except Exception as e:
        logger.error(f"Errore nell'invio via SendGrid: {str(e)}")
        raise e

def send_via_smtp(name: str, email: str, date: str, time: str, meeting_link: str):
    """
    Invia email tramite SMTP tradizionale.
    """
    try:
        # Configura i parametri SMTP in base al provider
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        
        if email_provider == "yahoo":
            smtp_server = "smtp.mail.yahoo.com"
            smtp_port = 587
        elif email_provider == "gmail":
            smtp_server = "smtp.gmail.com"
            smtp_port = 587
        else:
            # Configurazione generica
            smtp_server = os.getenv("SMTP_SERVER", "localhost")
            smtp_port = int(os.getenv("SMTP_PORT", 587))
        
        # Credenziali
        smtp_username = os.getenv("SMTP_USERNAME")
        smtp_password = os.getenv("SMTP_PASSWORD")
        sender_email = os.getenv("EMAIL_SENDER")
        
        # Verifica che tutte le variabili siano presenti
        if not all([smtp_server, smtp_port, smtp_username, smtp_password, sender_email]):
            raise ValueError("Configurazione SMTP incompleta. Verifica le variabili d'ambiente.")
        
        logger.info(f"Configurazione SMTP: server={smtp_server}, port={smtp_port}, username={smtp_username}")
        
        # Crea il messaggio email
        message = MIMEMultipart("alternative")
        message["Subject"] = f"Conferma Appuntamento - {date} alle {time}"
        message["From"] = sender_email
        message["To"] = email
        
        # Aggiunge i corpi all'email
        part1 = MIMEText(create_text_body(name, date, time, meeting_link), "plain")
        part2 = MIMEText(create_html_body(name, date, time, meeting_link), "html")
        message.attach(part1)
        message.attach(part2)
        
        # Invia l'email
        logger.info(f"Tentativo di invio email a {email}")
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.set_debuglevel(1)  # Abilita il debug
            server.starttls()
            server.login(smtp_username, smtp_password)
            server.sendmail(sender_email, email, message.as_string())
        
        logger.info(f"Email inviata con successo a {email}")
        
    except Exception as e:
        logger.error(f"Errore nell'invio via SMTP: {str(e)}")
        raise e

def create_text_body(name: str, date: str, time: str, meeting_link: str) -> str:
    """
    Crea il corpo dell'email in formato testo.
    """
    return f"""
Gentile {name},

confermiamo la prenotazione del Suo appuntamento:

Data: {date}
Ora: {time}

L'appuntamento si terrà in videochiamata Google Meet.

ISTRUZIONI PER LA VIDEOCHIAMATA:
1. All'orario dell'appuntamento, apra il seguente link:
   {meeting_link}

2. Quando aprirà il link, le verrà chiesto di creare una nuova riunione Meet.
   Questo avverrà automaticamente e creerà una videochiamata univoca per questo appuntamento.

3. Una volta creata la riunione, potrà condividere il link definitivo con eventuali altri partecipanti.

Le ricordiamo che l'appuntamento avrà una durata di 30 minuti.

Cordiali saluti,
Il nostro Team
"""

def create_html_body(name: str, date: str, time: str, meeting_link: str) -> str:
    """
    Crea il corpo dell'email in formato HTML.
    """
    return f"""
<html>
  <body>
    <p>Gentile {name},</p>
    <p>confermiamo la prenotazione del Suo appuntamento:</p>
    <ul>
      <li><b>Data:</b> {date}</li>
      <li><b>Ora:</b> {time}</li>
    </ul>
    <p>L'appuntamento si terrà in videochiamata Google Meet.</p>
    
    <h3>ISTRUZIONI PER LA VIDEOCHIAMATA:</h3>
    <ol>
      <li>All'orario dell'appuntamento, apra il seguente link:<br>
          <a href="{meeting_link}">{meeting_link}</a></li>
      <li>Quando aprirà il link, le verrà chiesto di creare una nuova riunione Meet.<br>
          Questo avverrà automaticamente e creerà una videochiamata univoca per questo appuntamento.</li>
      <li>Una volta creata la riunione, potrà condividare il link definitivo con eventuali altri partecipanti.</li>
    </ol>
    
    <p>Le ricordiamo che l'appuntamento avrà una durata di 30 minuti.</p>
    <br>
    <p>Cordiali saluti,<br>
       Il nostro Team</p>
  </body>
</html>
"""

# Per retrocompatibilità
send_email = send_confirmation_email