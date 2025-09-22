# Configurazione di Google Calendar per il Chatbot

Questa guida spiega come configurare correttamente Google Calendar per ricevere notifiche quando il chatbot crea nuovi appuntamenti.

## Prerequisiti

- Account Google con accesso a Google Calendar
- Chatbot configurato e funzionante
- Token OAuth2 generato correttamente

## Configurazione delle notifiche in Google Calendar

### 1. Accesso alle impostazioni

1. Apri [Google Calendar](https://calendar.google.com)
2. Clicca sull'ingranaggio delle **Impostazioni** in alto a destra
3. Seleziona **Impostazioni** dal menu

### 2. Configurazione delle notifiche generali

Nella sezione **Impostazioni di notifica**:

1. Verifica che **Notifiche desktop** sia attivo
2. Configura **Mostra notifiche posticipate** secondo le tue preferenze
3. Attiva o disattiva **Riproduci suoni di notifica**
4. Se desideri ricevere notifiche solo per eventi confermati, attiva **Inviami notifiche solo se ho risposto "Sì" o "Forse"**

### 3. Configurazione delle notifiche del calendario personale

1. Nella barra laterale sinistra, vai su **Impostazioni per i miei calendari**
2. Clicca sul tuo calendario principale (ad esempio "Antonio Trento")
3. Scorri fino alla sezione **Notifiche di eventi**

### 4. Aggiunta di notifiche per nuovi eventi

Nella sezione **Notifiche di eventi**, aggiungi le seguenti notifiche:

#### Notifiche all'orario dell'evento:
- **Metodo**: Email e/o Notifica desktop
- **Tempo**: All'orario dell'evento

#### Notifiche prima dell'evento:
- **Metodo**: Email e/o Notifica desktop
- **Tempo**: 30 minuti prima (o secondo le tue preferenze)

#### Notifiche per eventi che durano tutto il giorno:
- Configura secondo le tue esigenze nella sezione dedicata

### 5. Configurazione degli inviti

Nella sezione **Impostazioni evento**:

1. **Aggiungi inviti al mio calendario**: 
   - Cambia da "Solo se il mittente è noto" a "Sì"
   - Questo assicura che gli inviti creati dal chatbot vengano aggiunti automaticamente

2. **Consenti agli altri di vedere tutti gli inviti**:
   - Se desideri maggiore visibilità, attiva questa opzione
   - Utile se condividi il calendario con altri

3. **Aggiungi automaticamente videoconferenze di Google Meet**:
   - Mantieni attivo per creare automaticamente link Meet
   - Il chatbot gestisce comunque i link Meet in modo personalizzato

### 6. Autorizzazioni per gli invitati

Nella sezione **Impostazioni evento**:

1. **Modificare l'evento**: Consenti agli invitati di modificare l'evento
2. **Invitare altre persone**: Permetti agli invitati di aggiungere altri partecipanti
3. **Vedere l'elenco invitati**: Consenti agli invitati di vedere chi partecipa

## Configurazione avanzata

### 1. Privacy degli eventi email

Nella sezione **Impostazioni evento**:
- **Privacy degli eventi email**: 
  - "Solo io" per massima privacy
  - "Tutti gli invitati" per maggiore trasparenza

### 2. Sincronizzazione con altri servizi

1. **Sincronizza da Contatti**: 
   - Per aggiornare automaticamente gli eventi basati sui contatti
2. **Importazione ed esportazione**:
   - Utile per backup o migrazione di calendari

### 3. Visualizzazione personalizzata

Nella sezione **Opzioni di visualizzazione**:
- **Mostra fine settimana**: Se desideri vedere il weekend
- **Mostra eventi rifiutati**: Per nascondere eventi non confermati
- **Visualizza i calendari affiancati**: Nella visualizzazione Giorno
- **Inizia la settimana di**: Domenica o Lunedì

## Verifica della configurazione

### 1. Test della ricezione notifiche

Dopo aver configurato le notifiche:
1. Crea un test di prenotazione tramite il chatbot
2. Verifica di ricevere:
   - Notifica desktop
   - Email di notifica
   - Invito nel calendario

### 2. Controllo della cartella Spam

Se non ricevi email:
1. Controlla la cartella **Spam/Junk**
2. Aggiungi l'indirizzo mittente ai **Contatti sicuri**
3. Segnala l'email come **Non spam**

### 3. Verifica delle impostazioni del browser

1. Controlla che il browser permetta le **notifiche di Google Calendar**
2. Verifica le **impostazioni di blocco popup**
3. Assicurati che Google Calendar abbia i permessi necessari

## Troubleshooting

### Problemi comuni e soluzioni

#### Nessuna notifica ricevuta
1. **Verifica le impostazioni di notifica** come descritto sopra
2. **Controlla che l'applicazione OAuth2** abbia i permessi corretti
3. **Verifica che il token OAuth2** sia valido e non scaduto

#### Notifiche duplicate
1. **Riduci le notifiche** nella sezione Notifiche di eventi
2. **Disattiva notifiche desktop** se ricevi solo email
3. **Sincronizza le impostazioni** tra dispositivi

#### Email non recapitate
1. **Controlla il formato dell'indirizzo email** dell'utente
2. **Verifica che l'indirizzo mittente** sia corretto
3. **Controlla le impostazioni SMTP** del chatbot

#### Problemi con Google Meet
1. **Verifica che l'account Google** abbia accesso a Meet
2. **Controlla le impostazioni di privacy** del Meet
3. **Assicurati che l'applicazione** abbia i permessi per creare conferenze

## Best practices

### 1. Organizzazione del calendario
- Usa colori diversi per tipi di appuntamenti diversi
- Crea calendari separati per categorie (lavoro, personale, ecc.)
- Mantieni il calendario principale pulito e organizzato

### 2. Gestione delle notifiche
- Configura notifiche multiple per eventi importanti
- Usa tempi diversi per notifiche (5 min, 30 min, 1 ora)
- Personalizza le notifiche per tipi di evento diversi

### 3. Sicurezza e privacy
- Limita le autorizzazioni per gli invitati secondo le necessità
- Usa impostazioni di privacy appropriate per ogni tipo di evento
- Revoca regolarmente i permessi per applicazioni non più utilizzate

### 4. Manutenzione
- Controlla regolarmente le impostazioni di notifica
- Aggiorna le impostazioni quando cambiano le esigenze
- Verifica periodicamente il funzionamento del chatbot

## Risorse utili

- [Guida ufficiale di Google Calendar](https://support.google.com/calendar)
- [Impostazioni di sicurezza di Google](https://myaccount.google.com/security)
- [Console di Google Cloud](https://console.cloud.google.com/) per gestire le API
- [Documentazione OAuth2](https://developers.google.com/identity/protocols/oauth2)

Seguendo questa guida, dovresti essere in grado di ricevere correttamente tutte le notifiche quando il chatbot crea nuovi appuntamenti nel tuo calendario Google.