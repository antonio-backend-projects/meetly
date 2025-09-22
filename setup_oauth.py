#!/usr/bin/env python3
"""
Script per eseguire l'autenticazione OAuth2 con Google Calendar.
Questo script va eseguito una volta per ottenere il token di accesso.
Supporta sia l'ambiente con browser che WSL.
"""

import os
import json
import sys
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

# Scopes richiesti
SCOPES = ['https://www.googleapis.com/auth/calendar']

def main():
    """Esegue l'autenticazione OAuth2 e salva le credenziali."""
    creds = None
    
    # Se esiste un token salvato, lo carica
    if os.path.exists('credentials/token.json'):
        creds = Credentials.from_authorized_user_file('credentials/token.json', SCOPES)
    
    # Se non ci sono credenziali valide, esegue il flusso OAuth2
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing access token...")
            creds.refresh(Request())
        else:
            print("Eseguendo l'autenticazione OAuth2...")
            flow = InstalledAppFlow.from_client_secrets_file(
                'credentials/client_secret.json', SCOPES)
            
            # Controlla se è stato passato il parametro --no-browser
            if '--no-browser' in sys.argv:
                # Modalità senza browser - mostra l'URL manualmente
                # Imposta il redirect URI
                flow.redirect_uri = 'http://localhost'
                auth_url, state = flow.authorization_url(access_type='offline', prompt='consent')
                print("\n" + "="*80)
                print("AUTENTICAZIONE OAUTH2 - MODALITÀ MANUALE")
                print("="*80)
                print("Apri il seguente URL nel tuo browser:")
                print("\n" + auth_url + "\n")
                print("Dopo aver autorizzato l'applicazione, copia l'URL completo")
                print("a cui sei stato reindirizzato (incluso il codice) e incollalo qui sotto:")
                print("="*80)
                
                redirect_url = input("Inserisci l'URL di reindirizzamento completo: ")
                # Estrae il codice dall'URL
                if '?code=' in redirect_url:
                    code = redirect_url.split('?code=')[1].split('&')[0]
                elif '&code=' in redirect_url:
                    code = redirect_url.split('&code=')[1].split('&')[0]
                else:
                    code = redirect_url
                
                # Usa fetch_token per ottenere le credenziali
                flow.fetch_token(code=code)
                creds = flow.credentials
            else:
                # Modalità con browser
                try:
                    flow.redirect_uri = 'http://localhost:8080'
                    creds = flow.run_local_server(port=8080)
                except Exception as e:
                    if "could not locate runnable browser" in str(e):
                        print("\n" + "="*80)
                        print("ERRORE: Browser non trovato")
                        print("="*80)
                        print("Sembra che non sia disponibile un browser accessibile.")
                        print("Riesegui lo script con il parametro --no-browser:")
                        print("\n  python setup_oauth.py --no-browser\n")
                        print("="*80)
                        return
                    else:
                        raise e
        
        # Salva le credenziali per la prossima esecuzione
        with open('credentials/token.json', 'w') as token:
            token.write(creds.to_json())
        
        print("\nAutenticazione completata con successo!")
        print("Token salvato in credentials/token.json")
    
    # Testa l'accesso all'API
    try:
        service = build('calendar', 'v3', credentials=creds)
        # Esegue una chiamata di test
        calendar = service.calendars().get(calendarId='primary').execute()
        print(f"\nAccesso confermato al calendario: {calendar['summary']}")
    except Exception as error:
        print(f"Errore nel test dell'API: {error}")

if __name__ == '__main__':
    main()