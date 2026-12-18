// Live support chat (Requirement 13).
// The backend (Django Channels + WebSocket) is not ready yet, so this file simulates an agent.
// When it is ready, only openChatConnection() needs to change: keep the same returned shape
// ({ send, close }) and call onMessage / onTyping / onStatus when the socket receives events.

export const MAX_ATTACHMENT_MB = 10;
export const ALLOWED_ATTACHMENT_TYPES = ['application/pdf', 'image/', 'video/'];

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

const MOCK_AGENT = { name: 'Elif', role: 'Fragrance Advisor' };

function mockReply(text, hasFile) {
  const t = text.toLowerCase();
  if (hasFile && !text) return 'Thank you, I received your file. Let me take a look.';
  if (/order|track|deliver|shipping|kargo|sipariş/.test(t)) {
    return 'I can help with that. Could you share your order number? You can also see every order on the Orders page.';
  }
  if (/return|refund|iade/.test(t)) {
    return 'Returns are accepted within 30 days of delivery. Open Orders, choose the item and press "Request refund".';
  }
  if (/fresh|citrus|summer|vanilla|amber|oud|warm/.test(t)) {
    return 'Lovely choice. Open the Collection and filter by notes: I would start with the bestsellers there.';
  }
  if (/recommend|suggest|scent|perfume|öneri/.test(t)) {
    return 'With pleasure. Do you prefer fresh and citrus notes, or warmer ones like vanilla, amber and oud?';
  }
  return 'Thank you for your message. Let me check this for you.';
}

/**
 * Opens a chat connection.
 * @param {{ onMessage: (m) => void, onTyping: (isTyping: boolean) => void, onStatus: (s) => void }} handlers
 */
export function openChatConnection({ onMessage, onTyping, onStatus }) {
  const timers = new Set();
  const later = (fn, ms) => {
    const id = setTimeout(() => { timers.delete(id); fn(); }, ms);
    timers.add(id);
  };

  onStatus({ state: 'connecting' });
  later(() => onStatus({ state: 'connected', agent: MOCK_AGENT }), 900);

  return {
    send({ text, attachment }) {
      later(() => onTyping(true), 500);
      later(() => {
        onTyping(false);
        onMessage({
          id: crypto.randomUUID(),
          from: 'agent',
          text: mockReply(text, !!attachment),
          sentAt: new Date().toISOString(),
        });
      }, 1800);
    },
    close() {
      timers.forEach(clearTimeout);
      timers.clear();
    },
  };
}
