import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
import logging

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

load_dotenv()

def send_confirmation_email(name: str, email: str, date: str, time: str, meeting_link: str):
    try:
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        if email_provider == "sendgrid":
            return send_via_sendgrid(name, email, date, time, meeting_link)
        else:
            return send_via_smtp(name, email, date, time, meeting_link)
    except Exception as e:
        logger.error(f"Errore invio email: {str(e)}")
        raise e

def send_via_sendgrid(name: str, email: str, date: str, time: str, meeting_link: str):
    try:
        import sendgrid
        from sendgrid.helpers.mail import Mail
        sg = sendgrid.SendGridAPIClient(api_key=os.getenv("SENDGRID_API_KEY"))
        message = Mail(
            from_email=os.getenv("EMAIL_SENDER"),
            to_emails=email,
            subject=f"Conferma Appuntamento - {date} alle {time}",
            plain_text_content=create_text_body(name, date, time, meeting_link),
            html_content=create_html_body(name, date, time, meeting_link)
        )
        response = sg.send(message)
        logger.info(f"Email inviata via SendGrid: {response.status_code}")
    except Exception as e:
        logger.error(f"Errore SendGrid: {str(e)}")
        raise e

def send_via_smtp(name: str, email: str, date: str, time: str, meeting_link: str):
    try:
        email_provider = os.getenv("EMAIL_PROVIDER", "generic").lower()
        if email_provider == "yahoo":
            smtp_server = "smtp.mail.yahoo.com"; smtp_port = 587
        elif email_provider == "gmail":
            smtp_server = "smtp.gmail.com"; smtp_port = 587
        else:
            smtp_server = os.getenv("SMTP_SERVER", "localhost")
            smtp_port = int(os.getenv("SMTP_PORT", 587))

        smtp_username = os.getenv("SMTP_USERNAME")
        smtp_password = os.getenv("SMTP_PASSWORD")
        sender_email = os.getenv("EMAIL_SENDER")

        if not all([smtp_server, smtp_port, smtp_username, smtp_password, sender_email]):
            raise ValueError("Configurazione SMTP incompleta.")

        message = MIMEMultipart("alternative")
        message["Subject"] = f"Conferma Appuntamento - {date} alle {time}"
        message["From"] = sender_email
        message["To"] = email

        part1 = MIMEText(create_text_body(name, date, time, meeting_link), "plain")
        part2 = MIMEText(create_html_body(name, date, time, meeting_link), "html")
        message.attach(part1); message.attach(part2)

        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(smtp_username, smtp_password)
            server.sendmail(sender_email, email, message.as_string())

        logger.info(f"Email inviata con successo a {email}")

    except Exception as e:
        logger.error(f"Errore SMTP: {str(e)}")
        raise e

def create_text_body(name: str, date: str, time: str, meeting_link: str) -> str:
    return f"""
Gentile {name},

confermiamo la prenotazione del Suo appuntamento:

Data: {date}
Ora: {time}

L'appuntamento si terrà in videochiamata Google Meet.

Collegamento diretto alla riunione:
{meeting_link}

La durata dell'appuntamento è di 30 minuti.

Cordiali saluti,
Il nostro Team
"""

def create_html_body(name: str, date: str, time: str, meeting_link: str) -> str:
    return f"""
<html>
  <body>
    <p>Gentile {name},</p>
    <p>confermiamo la prenotazione del Suo appuntamento:</p>
    <ul>
      <li><b>Data:</b> {date}</li>
      <li><b>Ora:</b> {time}</li>
    </ul>
    <p>L'appuntamento si terrà in videochiamata <b>Google Meet</b>.</p>
    <p><b>Collegamento diretto:</b><br>
       <a href="{meeting_link}">{meeting_link}</a></p>
    <p>La durata dell'appuntamento è di 30 minuti.</p>
    <br>
    <p>Cordiali saluti,<br>Il nostro Team</p>
  </body>
</html>
"""

# Alias storico
send_email = send_confirmation_email