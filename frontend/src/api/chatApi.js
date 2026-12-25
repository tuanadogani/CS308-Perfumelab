import { request, USE_MOCK } from './client';
import { chatServer } from '../mocks/chatServer';

// Django creates the conversation. The local inbox still handles messages and claims.
// Conversation: { id, status: 'waiting' | 'active' | 'closed', createdAt, updatedAt,
//   agent: { id, name } | null, customer: { id, name, email, taxId, homeAddress } | null,
//   guestLabel, context: { cart, wishlist, orders } | null, messages: [Message] }
// Message: { id, from: 'customer' | 'agent' | 'system', text, attachment?, sentAt }
// Attachment: { name, type, size, url? }

export const MAX_ATTACHMENT_MB = 10;
export const ALLOWED_ATTACHMENT_TYPES = ['application/pdf', 'image/', 'video/'];
const INLINE_LIMIT = 2 * 1024 * 1024; // the mock keeps files up to 2 MB so the other tab can open them

/** Returns an error message, or null when the file can be sent. */
export function validateAttachment(file) {
  if (!ALLOWED_ATTACHMENT_TYPES.some((t) => file.type === t || (t.endsWith('/') && file.type.startsWith(t)))) {
    return 'Only PDF, image and video files can be sent.';
  }
  if (file.size > MAX_ATTACHMENT_MB * 1024 * 1024) {
    return `Files must be smaller than ${MAX_ATTACHMENT_MB} MB.`;
  }
  return null;
}

/** Turns a picked File into an attachment that can be sent. */
export function readAttachment(file) {
  const meta = { name: file.name, type: file.type, size: file.size };
  if (file.size > INLINE_LIMIT) return Promise.resolve(meta);
  return new Promise((resolve) => {
    const reader = new FileReader();
    reader.onload = () => resolve({ ...meta, url: reader.result });
    reader.onerror = () => resolve(meta);
    reader.readAsDataURL(file);
  });
}

/** Calls fn whenever any conversation changes (here or in another tab). Returns unsubscribe. */
export const subscribeToChats = (fn) => chatServer.subscribe(fn);

// Customer side
export const startConversation = async ({ customer = null, guestLabel = null, context = null }) => {
  if (USE_MOCK) return chatServer.start({ customer, guestLabel, context });

  const { guestToken, ...conversation } = await request('/chat/conversations/', {
    method: 'POST',
    body: customer ? {} : { guestLabel },
  });
  if (!conversation.id || (conversation.customer?.id ?? null) !== (customer?.id ?? null)
      || (!customer && !guestToken)) {
    throw new Error('Could not verify the chat session. Please reload and try again.');
  }
  if (guestToken) sessionStorage.setItem('ml_chat_token:' + conversation.id, guestToken);
  return chatServer.register({ ...conversation, context: customer ? context : null });
};
export const getConversation = async (id) => chatServer.get(id);
export const updateChatContext = async (id, context) => chatServer.updateContext(id, context);

// Both sides
export const sendChatMessage = async (id, from, { text = '', attachment = null }) =>
  chatServer.send(id, from, { text, attachment });
export const closeConversation = async (id, by) => chatServer.close(id, by);

// Support agent side
export const listConversations = async () => chatServer.list();
export const claimConversation = async (id, agent) => chatServer.claim(id, agent);
