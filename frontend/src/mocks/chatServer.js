// In-browser stand-in for the live chat backend (Requirement 13), used only with
// VITE_USE_MOCK=true. Conversations live in localStorage and every change is broadcast to the
// other tabs, so a customer tab and a support agent tab talk to each other in real time.

const DB_KEY = 'ml_chat_db';
const CHANNEL = 'ml_chat';
const INLINE_LIMIT = 2 * 1024 * 1024; // files up to 2 MB are kept so the other tab can open them
const listeners = new Set();
let channel = null;

const now = () => new Date().toISOString();
const minutesAgo = (m) => new Date(Date.now() - m * 60000).toISOString();
const uid = () => (crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`);

function emit() {
  listeners.forEach((fn) => fn());
}

function getChannel() {
  if (!channel && typeof BroadcastChannel !== 'undefined') {
    channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = emit;
  }
  return channel;
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e) => { if (e.key === DB_KEY) emit(); });
}

/** Demo conversations so the agent queue is never empty during a demo. */
function seed() {
  return {
    conversations: [
      {
        id: 'demo-ross',
        status: 'waiting',
        createdAt: minutesAgo(4),
        updatedAt: minutesAgo(1),
        agent: null,
        customer: {
          id: 1, name: 'Ross Customer', email: 'customer@demo.com',
          taxId: '11111111111', homeAddress: 'Kadıköy, Istanbul',
        },
        context: {
          cart: [{ productId: 3, name: 'Velours de Rose', quantity: 1, price: 2890 }],
          wishlist: [
            { id: 1, name: 'Nuit d’Ambre', price: 3450 },
            { id: 6, name: 'Cèdre Blanc', price: 2650 },
          ],
          orders: [
            {
              id: 1042, status: 'in_transit', total: '4200.00', createdAt: minutesAgo(60 * 24 * 2),
              shippingAddress: 'Kadıköy, Istanbul',
              items: [{ id: 1, productName: 'Oud Royale', quantity: 1, unitPrice: '4200.00' }],
            },
            {
              id: 987, status: 'delivered', total: '2650.00', createdAt: minutesAgo(60 * 24 * 21),
              shippingAddress: 'Kadıköy, Istanbul',
              items: [{ id: 2, productName: 'Cèdre Blanc', quantity: 1, unitPrice: '2650.00' }],
            },
          ],
        },
        messages: [
          { id: uid(), from: 'customer', text: 'Hi! My order #1042 was supposed to arrive yesterday. Where is it?', sentAt: minutesAgo(4) },
          { id: uid(), from: 'customer', text: 'I attached the invoice.', attachment: { name: 'invoice-1042.pdf', type: 'application/pdf', size: 84213 }, sentAt: minutesAgo(1) },
        ],
      },
      {
        id: 'demo-guest',
        status: 'waiting',
        createdAt: minutesAgo(2),
        updatedAt: minutesAgo(2),
        agent: null,
        customer: null,
        guestLabel: 'Guest 4821',
        context: null,
        messages: [
          { id: uid(), from: 'customer', text: 'Do you ship to Izmir? And how long does it take?', sentAt: minutesAgo(2) },
        ],
      },
    ],
  };
}

function load() {
  try {
    const db = JSON.parse(localStorage.getItem(DB_KEY));
    if (db?.conversations) return db;
  } catch { /* fall through to a fresh database */ }
  const db = seed();
  save(db, false);
  return db;
}

function save(db, notify = true) {
  try {
    localStorage.setItem(DB_KEY, JSON.stringify(db));
  } catch {
    // Storage full (large attachments): keep file names, drop the file contents, try again.
    db.conversations.forEach((c) => c.messages.forEach((m) => { if (m.attachment) delete m.attachment.url; }));
    localStorage.setItem(DB_KEY, JSON.stringify(db));
  }
  if (notify) {
    getChannel()?.postMessage('changed');
    emit();
  }
}

function update(id, fn) {
  const db = load();
  const conversation = db.conversations.find((c) => c.id === id);
  if (!conversation) throw new Error('Conversation not found');
  fn(conversation);
  conversation.updatedAt = now();
  save(db);
  return conversation;
}

const systemMessage = (text) => ({ id: uid(), from: 'system', text, sentAt: now() });

export const chatServer = {
  subscribe(fn) {
    getChannel();
    listeners.add(fn);
    return () => listeners.delete(fn);
  },

  list() {
    return load().conversations;
  },

  get(id) {
    return load().conversations.find((c) => c.id === id) ?? null;
  },

  start({ customer }) {
    const db = load();
    const conversation = {
      id: uid(), status: 'waiting', createdAt: now(), updatedAt: now(), agent: null,
      customer, guestLabel: customer ? null : `Guest ${Math.floor(1000 + Math.random() * 9000)}`, context: null, messages: [],
    };
    db.conversations.push(conversation);
    save(db);
    return conversation;
  },

  /** Turns a picked File into an attachment. */
  readFile(file) {
    const meta = { name: file.name, type: file.type, size: file.size };
    if (file.size > INLINE_LIMIT) return Promise.resolve(meta);
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve({ ...meta, url: reader.result });
      reader.onerror = () => resolve(meta);
      reader.readAsDataURL(file);
    });
  },

  send(id, from, { text, attachment }) {
    return update(id, (c) => {
      if (c.status === 'closed') throw new Error('This chat has ended');
      c.messages.push({ id: uid(), from, text, ...(attachment && { attachment }), sentAt: now() });
    });
  },

  claim(id, agent) {
    return update(id, (c) => {
      if (c.status !== 'waiting') throw new Error('Another agent already took this chat');
      c.status = 'active';
      c.agent = agent;
      c.messages.push(systemMessage(`${agent.name} joined the chat`));
    });
  },

  close(id, by) {
    return update(id, (c) => {
      if (c.status === 'closed') return;
      c.status = 'closed';
      c.closedAt = now();
      c.messages.push(systemMessage(by === 'agent' ? 'The advisor ended the chat' : 'The customer ended the chat'));
    });
  },

  /** Test helper. */
  reset() {
    localStorage.removeItem(DB_KEY);
    emit();
  },
};
