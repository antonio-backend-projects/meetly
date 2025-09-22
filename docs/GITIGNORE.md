# File Ignorati da Git

Questo progetto utilizza un file `.gitignore` per escludere file sensibili e temporanei dal controllo versione.

## File e Directory Ignorate

I seguenti file e directory sono ignorati da Git per motivi di sicurezza e privacy:

- `.env` - File con le variabili d'ambiente (contiene API keys, password, ecc.)
- `credentials/` - Directory con le credenziali OAuth2 e i token
- `logs/` - Directory con i file di log
- `venv/` - Ambiente virtuale Python
- File temporanei, cache, backup, ecc.

## File di Esempio

Per facilitare la configurazione iniziale, sono stati creati dei file di esempio per i file che vengono ignorati:

1. **`.env.example`** - File di esempio per le variabili d'ambiente
2. **`credentials/client_secret.json.example`** - File di esempio per le credenziali OAuth2
3. **`credentials/token.json.example`** - File di esempio per il token OAuth2

## Configurazione Iniziale

Per configurare il progetto per la prima volta:

1. **Copiare il file `.env.example` in `.env`**:
   ```bash
   cp .env.example .env
   ```
   Poi modifica il file `.env` con i tuoi valori reali.

2. **Copiare i file di esempio delle credenziali**:
   ```bash
   cp credentials/client_secret.json.example credentials/client_secret.json
   cp credentials/token.json.example credentials/token.json
   ```
   Poi sostituisci i valori di esempio con le tue credenziali reali.

3. **Configurare le variabili d'ambiente**:
   Modifica il file `.env` con i tuoi valori reali per:
   - `OPENAI_API_KEY`
   - `CHATBOT_API_TOKEN`
   - Credenziali Google Calendar
   - Configurazione email
   - Fasce orarie disponibili

4. **Configurare le credenziali OAuth2**:
   Sostituisci i valori nel file `credentials/client_secret.json` con le tue credenziali reali ottenute da Google Cloud Console.

## Sicurezza

**IMPORTANTE**: Non committare mai i file `.env` e `credentials/*` nel repository. Contengono informazioni sensibili che potrebbero essere sfruttate da malintenzionati.

Il file `.gitignore` si assicura che questi file non vengano committati accidentalmente.

## Best Practices

1. **Usa password complesse**: Genera token e password casuali e complesse
2. **Limita i permessi**: Fornisci solo i permessi necessari per ogni servizio
3. **Ruota regolarmente le credenziali**: Cambia periodicamente le API key e le password
4. **Usa App Password per Yahoo/Gmail**: Non usare la password principale dell'account
5. **Mantieni i file fuori dal controllo versione**: Il `.gitignore` si assicura che i file sensibili non vengano committati

## Verifica della Configurazione

Per verificare che i file siano configurati correttamente:

```bash
# Verifica che i file di esempio esistano
ls -la .env.example
ls -la credentials/*.example

# Verifica che i file reali esistano (dopo la configurazione)
ls -la .env
ls -la credentials/client_secret.json
ls -la credentials/token.json

# Verifica che i file sensibili siano ignorati da git
git status
```

Se i file `.env` e `credentials/*` non appaiono in `git status`, la configurazione è corretta.