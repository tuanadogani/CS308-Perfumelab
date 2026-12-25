import { USE_MOCK, request, requestBlob } from './client';
import { openChatSocket } from './chatSocket';
import { chatServer } from '../mocks/chatServer';

// Live support chat (Requirement 13), used by the customer widget and the support agent screen.
// Backend: backend/chat (HTTP in views.py, WebSocket in consumers.py).
// With VITE_USE_MOCK=true everything goes to mocks/chatServer.js instead (no backend).
//
// Conversation: { id, status: 'waiting' | 'active' | 'closed', createdAt, updatedAt,
//   agent: { id, name } | null, customer: { id, name } | null, guestLabel, messages: [Message] }
// In the agent's list `messages` is replaced by `lastMessage`.
// Message: { id, from: 'customer' | 'agent' | 'system', text, attachment: Attachment | null, sentAt }
// Attachment: { id, name, type, size }  (mock: { name, type, size, url? })

export const MAX_ATTACHMENT_MB = 10;
export const ALLOWED_ATTACHMENT_TYPES = [
  'application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp',
  'video/mp4', 'video/quicktime', 'video/webm',
];

/** Returns an error message, or null when the file can be sent. The server checks again. */
export function validateAttachment(file) {
  if (!ALLOWED_ATTACHMENT_TYPES.includes(file.type)) {
    return 'Only PDF, image (PNG, JPEG, GIF, WebP) and video (MP4, MOV, WebM) files can be sent.';
  }
  if (file.size > MAX_ATTACHMENT_MB * 1024 * 1024) {
    return `Files must be smaller than ${MAX_ATTACHMENT_MB} MB.`;
  }
  return null;
}

// The customer's current chat. Kept per tab like the login session (sessionStorage), so it
// survives a reload. A guest proves ownership with the secret token.
const ID_KEY = 'ml_chat_id';
const TOKEN_KEY = 'ml_chat_token';
const guestToken = () => sessionStorage.getItem(TOKEN_KEY);
const guestHeaders = () => (guestToken() ? { 'X-Chat-Token': guestToken() } : {});

export const savedConversationId = () => sessionStorage.getItem(ID_KEY);
export const SEEN_KEY = 'ml_chat_seen'; // how many of its messages were read
export function forgetConversation() {
  sessionStorage.removeItem(SEEN_KEY);
  sessionStorage.removeItem(ID_KEY);
  sessionStorage.removeItem(TOKEN_KEY);
}

const chatPath = (id, action = '') => `/chat/conversations/${encodeURIComponent(id)}/${action}`;
const call = (path, options = {}) => request(path, { ...options, headers: guestHeaders() });

// Customer side

/**
 * Starts a chat with its first message: a text or a file (or both).
 * The server links a logged-in customer by the JWT; `customer` is only for the mock.
 */
export async function startConversation({ text = '', file = null, customer = null }) {
  const conversation = USE_MOCK
    ? chatServer.start({ customer })
    : await request('/chat/conversations/', { method: 'POST', body: { text: file ? '' : text } });
  if ((conversation.customer?.id ?? null) !== (customer?.id ?? null)) {
    throw new Error('Could not verify the chat session. Please reload and try again.');
  }
  sessionStorage.setItem(ID_KEY, conversation.id);
  const token = conversation.guestToken ?? (USE_MOCK && !customer ? 'mock' : null);
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
  if (file) await sendAttachment(conversation.id, 'customer', { text, file });
  else if (USE_MOCK) chatServer.send(conversation.id, 'customer', { text });
  return conversation;
}

/**
 * Called on login, before the new access token is set. A guest chat never becomes part of an
 * account: it is ended, so no agent waits for an answer, and the account starts with an empty chat.
 */
export function leaveGuestConversation() {
  if (guestToken()) closeConversation(savedConversationId(), 'customer').catch(() => {});
  forgetConversation();
}

// Both sides

export const getConversation = async (id) => (USE_MOCK ? chatServer.get(id) : call(chatPath(id)));

export const closeConversation = async (id, by) =>
  (USE_MOCK ? chatServer.close(id, by) : call(chatPath(id, 'close/'), { method: 'POST' }));

/** Live connection to one chat: { send(text), close() }. Events: see chatSocket.js. */
export function connectToConversation(id, { from, onEvent }) {
  if (!USE_MOCK) {
    return openChatSocket(`/ws/chat/conversations/${encodeURIComponent(id)}/`, { guestToken: guestToken(), onEvent });
  }
  const reload = () => onEvent({ type: 'ready' });
  const close = chatServer.subscribe(reload);
  queueMicrotask(reload);
  return { close, send: async (text) => chatServer.send(id, from, { text }) };
}

/** Sends a file, with an optional text, as one message. */
export async function sendAttachment(id, from, { text = '', file }) {
  if (USE_MOCK) return chatServer.send(id, from, { text, attachment: await chatServer.readFile(file) });
  const body = new FormData();
  body.append('file', file);
  if (text) body.append('text', text);
  return call(chatPath(id, 'attachments/'), { method: 'POST', body });
}

export const downloadAttachment = (conversationId, attachmentId) =>
  requestBlob(chatPath(conversationId, `attachments/${attachmentId}/`), { headers: guestHeaders() });

// Support agent side

/** Waiting chats of everyone, then this agent's own active and closed chats. */
export async function listConversations() {
  if (!USE_MOCK) return request('/chat/conversations/');
  return chatServer.list().map((c) => ({ ...c, lastMessage: c.messages.filter((m) => m.from !== 'system').at(-1) ?? null }));
}

/** Calls fn when the list may have changed, and after every (re)connection. Returns unsubscribe. */
export function subscribeToQueue(fn) {
  if (USE_MOCK) return chatServer.subscribe(fn);
  const socket = openChatSocket('/ws/chat/queue/', { onEvent: (e) => { if (e.type !== 'denied') fn(); } });
  return socket.close;
}

export const claimConversation = async (id, agent) =>
  (USE_MOCK ? chatServer.claim(id, agent) : request(chatPath(id, 'claim/'), { method: 'POST' }));

/** Details of a logged-in customer: { customer, orders, cart, wishlist }; customer is null for guests. */
export async function getCustomerContext(id) {
  if (USE_MOCK) {
    const { customer, context } = chatServer.get(id);
    return { orders: [], cart: [], wishlist: [], ...context, customer };
  }
  const { customer, orders, cart, wishlist } = await request(chatPath(id, 'context/'));
  return {
    customer,
    orders,
    cart: cart.items.map(({ productId, name, quantity, unitPrice }) => ({ productId, name, quantity, price: unitPrice })),
    wishlist: wishlist.map(({ productId, name, price }) => ({ id: productId, name, price })),
  };
}
