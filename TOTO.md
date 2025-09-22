# To do chatbot

1. creare il repo e un buon nome progetto
2. migliorare la comunicazione del bot è un po meccanica (per appuntamenti)
    - riuscire a interpretare ad esempio 'prenota per venertdi prossimo'
3. Integrare le faq su antoniotrento.net se in frontend si chiedono info dovra essere in grado di identificare l'intento e rispondere magari basandosi su un DB che ha le info necessarie




# esempio problema punto 2 su chat
 Ciao! Sono il tuo assistente virtuale. Come posso aiutarti oggi?
Ciao vorrei prenotare una call per venerdì prossimo alle 10
Posso aiutarti con la prenotazione della call. Per favore, forniscimi le seguenti informazioni: 1. Qual è il tuo nome completo? 2. Qual è il tuo indirizzo email valido? 3. Confermi che la data per l'appuntamento è venerdì prossimo alle 10:00?
il mio nome è Antonio Cosenza la mia email ndonio83@hotmail.it
Grazie, Antonio. La tua email è ndonio83@hotmail.it. Posso confermare che la data per l'appuntamento è venerdì prossimo alle 10:00. Confermi questi dettagli per la prenotazione?
si
Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto...
Confermi l'appuntamento per Antonio Cosenza il YYYY-MM-DD alle 10:00?
Conferma appuntamento
no è il giorno 30-09-2025 alle 10:00
Grazie per la correzione, Antonio. Ecco i dettagli corretti per la prenotazione: { "appointment_details": { "name": "Antonio Cosenza", "email": "ndonio83@hotmail.it", "date": "2025-09-30", "time": "10:00" } }
si esatto
Ho raccolto tutte le informazioni necessarie. Verifico subito la disponibilità dello slot richiesto...
Confermi l'appuntamento per Antonio Cosenza il 2025-09-30 alle 10:00?
Conferma appuntamento
Appuntamento confermato! Il link per la videochiamata è: https://meet.google.com/gyg-yefd-jns