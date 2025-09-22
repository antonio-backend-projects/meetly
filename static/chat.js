// Configurazione dell'API
const API_BASE_URL = '/api';
const CHATBOT_API_TOKEN = 'token_segreto_per_autenticazione'; // Da sostituire con il token reale

// Elementi DOM
const chatButton = document.getElementById('chat-button');
const chatModal = document.getElementById('chat-modal');
const closeChat = document.getElementById('close-chat');
const chatMessages = document.getElementById('chat-messages');
const userInput = document.getElementById('user-input');
const sendButton = document.getElementById('send-button');

// Genera un ID utente casuale (in un'applicazione reale, questo dovrebbe essere gestito dal server)
const userId = 'user_' + Math.random().toString(36).substr(2, 9);

// Apri la chat quando si clicca sul pulsante
chatButton.addEventListener('click', () => {
    chatModal.classList.add('open');
    userInput.focus();
    
    // Aggiungi il messaggio di benvenuto se è la prima volta
    if (chatMessages.children.length === 0) {
        addMessageToChat("Ciao! Sono il tuo assistente virtuale. Come posso aiutarti oggi?", 'bot');
    }
});

// Chiudi la chat quando si clicca sulla X
closeChat.addEventListener('click', () => {
    chatModal.classList.remove('open');
});

// Invia il messaggio quando si preme il pulsante Invia
sendButton.addEventListener('click', sendMessage);

// Invia il messaggio quando si preme Enter
userInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') {
        sendMessage();
    }
});

// Funzione per inviare il messaggio
function sendMessage() {
    const message = userInput.value.trim();
    if (message) {
        // Aggiungi il messaggio dell'utente alla chat
        addMessageToChat(message, 'user');
        
        // Cancella l'input
        userInput.value = '';
        
        // Invia il messaggio all'API
        fetch(`${API_BASE_URL}/chat/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'Authorization': `Bearer ${CHATBOT_API_TOKEN}`
            },
            body: JSON.stringify({
                message: message,
                user_id: userId
            })
        })
        .then(response => response.json())
        .then(data => {
            // Aggiungi la risposta del bot alla chat
            addMessageToChat(data.response, 'bot');
            
            // Se ci sono dettagli per l'appuntamento, mostra l'opzione per confermarlo
            if (data.appointment_details) {
                showAppointmentConfirmation(data.appointment_details);
            }
        })
        .catch(error => {
            console.error('Errore:', error);
            addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
        });
    }
}

// Funzione per aggiungere un messaggio alla chat
function addMessageToChat(text, sender) {
    const messageDiv = document.createElement('div');
    messageDiv.classList.add('message');
    messageDiv.classList.add(sender + '-message');
    messageDiv.textContent = text;
    chatMessages.appendChild(messageDiv);
    
    // Scorri verso il basso per vedere il nuovo messaggio
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Funzione per mostrare l'opzione di conferma appuntamento
function showAppointmentConfirmation(details) {
    const confirmationText = `Confermi l'appuntamento per ${details.name} il ${details.date} alle ${details.time}?`;
    addMessageToChat(confirmationText, 'bot');
    
    // Crea un link cliccabile per confermare
    const confirmLink = document.createElement('span');
    confirmLink.classList.add('appointment-link');
    confirmLink.textContent = 'Conferma appuntamento';
    confirmLink.addEventListener('click', () => {
        confirmAppointment(details);
    });
    
    const messageDiv = document.createElement('div');
    messageDiv.classList.add('message', 'bot-message');
    messageDiv.appendChild(confirmLink);
    chatMessages.appendChild(messageDiv);
    
    // Scorri verso il basso
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Funzione per confermare l'appuntamento
function confirmAppointment(details) {
    fetch(`${API_BASE_URL}/chat/confirm_appointment`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${CHATBOT_API_TOKEN}`
        },
        body: JSON.stringify({
            user_id: userId,
            name: details.name,
            email: details.email,
            date: details.date,
            time: details.time
        })
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            addMessageToChat(`Appuntamento confermato! Il link per la videochiamata è: ${data.meeting_link}`, 'bot');
        } else {
            addMessageToChat('Si è verificato un errore nella conferma dell\'appuntamento.', 'bot');
        }
    })
    .catch(error => {
        console.error('Errore:', error);
        addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
    });
}