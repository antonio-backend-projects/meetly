// Config
const API_BASE_URL = '/api';

// DOM
const chatButton   = document.getElementById('chat-button');
const chatModal    = document.getElementById('chat-modal');
const closeChat    = document.getElementById('close-chat');
const chatMessages = document.getElementById('chat-messages');
const userInput    = document.getElementById('user-input');
const sendButton   = document.getElementById('send-button');

// user id pseudo-random (in prod gestiscilo server-side)
const userId = 'user_' + Math.random().toString(36).substr(2, 9);

// stato invio + riferimento indicatore
let isSending = false;
let typingEl = null;

// Open
chatButton.addEventListener('click', () => {
  chatModal.classList.add('open');
  userInput.focus();
  if (chatMessages.children.length === 0) {
    addMessageToChat("Ciao! Posso aiutarti a prenotare un appuntamento o rispondere alle tue domande. 😊", 'bot');
  }
});

// Close
closeChat.addEventListener('click', () => {
  chatModal.classList.remove('open');
});

// Send events
sendButton.addEventListener('click', sendMessage);
userInput.addEventListener('keypress', (e) => {
  if (e.key === 'Enter') sendMessage();
});

function sendMessage() {
  const message = userInput.value.trim();
  if (!message || isSending) return;

  addMessageToChat(message, 'user');
  userInput.value = '';

  // UI: blocca invio + mostra indicator
  isSending = true;
  sendButton.disabled = true;
  showTypingIndicator();

  fetch(`${API_BASE_URL}/chat/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' }, // niente bearer nel frontend
    body: JSON.stringify({ message, user_id: userId })
  })
  .then(async (r) => {
    // prova a leggere JSON sempre; se fallisce lancia
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data?.detail || 'Errore server');
    return data;
  })
  .then(data => {
    hideTypingIndicator();
    addMessageToChat(data.response || '✓', 'bot');
    if (data.appointment_details) {
      showAppointmentConfirmation(data.appointment_details);
    }
  })
  .catch(err => {
    console.error(err);
    hideTypingIndicator();
    addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
  })
  .finally(() => {
    isSending = false;
    sendButton.disabled = false;
    userInput.focus();
  });
}

function addMessageToChat(text, sender) {
  const messageDiv = document.createElement('div');
  messageDiv.classList.add('message', `${sender}-message`);
  // preserva le nuove linee senza iniettare HTML
  messageDiv.textContent = text || '';
  chatMessages.appendChild(messageDiv);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function showAppointmentConfirmation(details) {
  const confirmationText = `Confermi l'appuntamento per ${details.name} il ${details.date} alle ${details.time}?`;
  addMessageToChat(confirmationText, 'bot');

  const confirmLink = document.createElement('span');
  confirmLink.classList.add('appointment-link');
  confirmLink.textContent = 'Conferma appuntamento';
  confirmLink.addEventListener('click', () => confirmAppointment(details));

  const messageDiv = document.createElement('div');
  messageDiv.classList.add('message', 'bot-message');
  messageDiv.appendChild(confirmLink);
  chatMessages.appendChild(messageDiv);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function confirmAppointment(details) {
  if (isSending) return;
  isSending = true;
  sendButton.disabled = true;
  showTypingIndicator();

  fetch(`${API_BASE_URL}/chat/confirm_appointment`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      user_id: userId,
      name: details.name,
      email: details.email,
      date: details.date,
      time: details.time
    })
  })
  .then(async (r) => {
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data?.detail || 'Errore conferma');
    return data;
  })
  .then(data => {
    hideTypingIndicator();
    if (data.success) {
      addMessageToChat(`Appuntamento confermato! Link: ${data.meeting_link}`, 'bot');
    } else {
      addMessageToChat("Errore nella conferma dell'appuntamento.", 'bot');
    }
  })
  .catch(err => {
    console.error(err);
    hideTypingIndicator();
    addMessageToChat('Si è verificato un errore. Riprova più tardi.', 'bot');
  })
  .finally(() => {
    isSending = false;
    sendButton.disabled = false;
    userInput.focus();
  });
}

/* ---------- Typing indicator ---------- */
function showTypingIndicator() {
  if (typingEl) return; // evita duplicati
  typingEl = document.createElement('div');
  typingEl.className = 'typing-indicator';
  typingEl.innerHTML = `
    <span class="dot"></span>
    <span class="dot"></span>
    <span class="dot"></span>
  `;
  chatMessages.appendChild(typingEl);
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function hideTypingIndicator() {
  if (!typingEl) return;
  typingEl.remove();
  typingEl = null;
}
