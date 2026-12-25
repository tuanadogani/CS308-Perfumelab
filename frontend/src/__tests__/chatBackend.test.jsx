// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import ChatWidget from '../components/chat/ChatWidget';
import SupportDashboard from '../pages/admin/SupportDashboard';
import { getAccessToken, setAccessToken } from '../api/client';
import { openChatSocket } from '../api/chatSocket';

// The chat against the real API shapes (backend/chat): HTTP calls and the WebSocket protocol.

const auth = vi.hoisted(() => ({ user: null }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: auth.user }) }));

class FakeSocket {
  static all = [];
  constructor(url) { this.url = url; this.sent = []; FakeSocket.all.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.closed = true; }
  open() { this.onopen(); this.receive({ type: 'ready' }); }
  receive(event) { this.onmessage({ data: JSON.stringify(event) }); }
  drop(code = 1006) { return this.onclose({ code }); }
}
const lastSocket = () => FakeSocket.all.at(-1);

const at = '2026-12-20T10:00:00+03:00';
const message = (id, from, text, attachment = null) => ({ id, from, text, attachment, sentAt: at });
const chat = (extra = {}) => ({
  id: 'c1', status: 'waiting', createdAt: at, updatedAt: at, agent: null, customer: null,
  guestLabel: 'Guest 1234', messages: [message(1, 'customer', 'Hello')], ...extra,
});

let routes;
let calls;
beforeEach(() => {
  FakeSocket.all = [];
  calls = [];
  routes = {};
  vi.stubGlobal('WebSocket', FakeSocket);
  vi.stubGlobal('fetch', vi.fn(async (url, options) => {
    const key = `${options.method ?? 'GET'} ${url}`;
    calls.push({ key, ...options });
    const [status, data] = routes[key] ?? [404, { detail: 'Not found.' }];
    return new Response(JSON.stringify(data), { status });
  }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  setAccessToken(null);
  auth.user = null;
});

const CHATS = '/api/chat/conversations/';
const type = (text) => {
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
};

async function startGuestChat() {
  routes[`POST ${CHATS}`] = [201, { ...chat(), guestToken: 'secret' }];
  routes[`GET ${CHATS}c1/`] = [200, chat()];
  render(<ChatWidget />);
  fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
  type('Hello');
  await waitFor(() => expect(FakeSocket.all.length).toBe(1));
  await act(async () => lastSocket().open());
  await screen.findByText('Hello');
}

describe('customer widget', () => {
  it('starts a guest chat and logs in to the WebSocket with the guest token, not in the URL', async () => {
    await startGuestChat();
    expect(JSON.parse(calls[0].body)).toEqual({ text: 'Hello' });
    expect(lastSocket().url).toBe('ws://localhost:3000/ws/chat/conversations/c1/');
    expect(lastSocket().sent[0]).toEqual({ type: 'auth', guestToken: 'secret' });
    expect(calls.at(-1).headers['X-Chat-Token']).toBe('secret');
  });

  it('sends text over the WebSocket and shows it once', async () => {
    await startGuestChat();
    type('Second');
    const { ref } = lastSocket().sent.at(-1);
    expect(lastSocket().sent.at(-1)).toMatchObject({ type: 'message', text: 'Second' });
    await act(async () => {
      lastSocket().receive({ type: 'message', message: message(2, 'customer', 'Second') });
      lastSocket().receive({ type: 'sent', ref, message: message(2, 'customer', 'Second') });
    });
    expect(screen.getAllByText('Second').filter((e) => e.tagName === 'P')).toHaveLength(1);
    expect(screen.getByLabelText('Message').value).toBe('');
  });

  it('shows the agent joining, replying and closing live', async () => {
    await startGuestChat();
    await act(async () => {
      lastSocket().receive({ type: 'conversation', conversation: { id: 'c1', status: 'active', agent: { id: 4, name: 'Joey Support' } } });
      lastSocket().receive({ type: 'message', message: message(3, 'agent', 'How can I help?') });
    });
    expect(screen.getByText('Support Advisor · Online')).toBeTruthy();
    expect(screen.getByText('How can I help?')).toBeTruthy();
    await act(async () => lastSocket().receive({ type: 'conversation', conversation: { id: 'c1', status: 'closed' } }));
    expect(screen.getByRole('button', { name: 'Start a new chat' })).toBeTruthy();
  });

  it('keeps the text in the box when the server refuses it', async () => {
    await startGuestChat();
    type('Too late');
    const { ref } = lastSocket().sent.at(-1);
    await act(async () => lastSocket().receive({ type: 'error', ref, message: 'This chat has ended.' }));
    expect(screen.getByRole('alert').textContent).toBe('This chat has ended.');
    expect(screen.getByLabelText('Message').value).toBe('Too late');
  });

  it('uploads a file as multipart form data', async () => {
    await startGuestChat();
    routes[`POST ${CHATS}c1/attachments/`] = [201, message(2, 'customer', '', { id: 9, name: 'a.pdf', type: 'application/pdf', size: 2048 })];
    const file = new File(['%PDF-'], 'a.pdf', { type: 'application/pdf' });
    fireEvent.change(screen.getByTestId('chat-file'), { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
    expect(await screen.findByRole('button', { name: 'Download a.pdf' })).toBeTruthy();
    const upload = calls.find((c) => c.key.endsWith('/attachments/'));
    expect(upload.body.get('file').name).toBe('a.pdf');
    expect(upload.headers['Content-Type']).toBeUndefined(); // the browser adds the boundary
  });

  it('ends the guest chat on login and shows the account an empty chat', async () => {
    const { AuthProvider, useAuth } = await vi.importActual('../context/AuthContext');
    let session;
    const App = () => { session = useAuth(); auth.user = session.user; return <ChatWidget />; };
    sessionStorage.setItem('ml_chat_id', 'c1');
    sessionStorage.setItem('ml_chat_token', 'secret');
    routes[`GET ${CHATS}c1/`] = [200, chat()];
    routes[`POST ${CHATS}c1/close/`] = [200, chat({ status: 'closed' })];
    routes['POST /api/auth/login/'] = [200, { access: 'jwt', refresh: 'r' }];
    routes['GET /api/auth/me/'] = [200, { id: 1, name: 'Ross Customer', role: 'customer' }];
    render(<AuthProvider><App /></AuthProvider>);
    fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
    await act(async () => lastSocket().open());
    await screen.findByText('Hello');

    await act(async () => { await session.login({ email: 'a', password: 'b' }); });
    const close = calls.find((c) => c.key === `POST ${CHATS}c1/close/`);
    expect(close.headers['X-Chat-Token']).toBe('secret');
    expect(close.headers.Authorization).toBeUndefined();
    expect(FakeSocket.all[0].closed).toBe(true);
    expect(FakeSocket.all.length).toBe(1);
    expect(sessionStorage.getItem('ml_chat_id')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
    expect(screen.getByText(/Hello, Ross/)).toBeTruthy();
    expect(screen.queryByText('Hello')).toBeNull();
  });

  it('shows why a quick reply could not start a chat', async () => {
    routes[`POST ${CHATS}`] = [429, { detail: 'Request was throttled.' }];
    render(<ChatWidget />);
    fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
    fireEvent.click(screen.getByRole('button', { name: 'Where is my order?' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Request was throttled.');
    expect(sessionStorage.getItem('ml_chat_id')).toBeNull();
  });

  it('does not open a chat that the server linked to a different person', async () => {
    auth.user = { id: 1, name: 'Ross Customer', role: 'customer' };
    routes[`POST ${CHATS}`] = [201, chat({ customer: { id: 2, name: 'Someone Else' } })];
    render(<ChatWidget />);
    fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
    type('Hello');
    expect((await screen.findByRole('alert')).textContent).toMatch(/Could not verify/);
    expect(FakeSocket.all).toHaveLength(0);
  });

  it('forgets a saved chat that belongs to someone else', async () => {
    sessionStorage.setItem('ml_chat_id', 'c1');
    render(<ChatWidget />);
    await waitFor(() => expect(FakeSocket.all.length).toBe(1));
    await act(async () => { await lastSocket().drop(4404); });
    expect(sessionStorage.getItem('ml_chat_id')).toBeNull();
    expect(FakeSocket.all.length).toBe(1); // no reconnect
  });
});

describe('support agent screen', () => {
  it('reloads the queue on an event and loads messages and details only after the claim', async () => {
    auth.user = { id: 4, name: 'Joey Support', role: 'support_agent' };
    const { messages, ...summary } = chat({ customer: { id: 1, name: 'Ross Customer' }, guestLabel: null });
    const active = { ...summary, status: 'active', agent: { id: 4, name: 'Joey Support' } };
    routes[`GET ${CHATS}`] = [200, []];
    render(<SupportDashboard />);
    await screen.findByText('The queue is empty.');

    routes[`GET ${CHATS}`] = [200, [{ ...summary, lastMessage: messages[0] }]];
    await act(async () => { lastSocket().open(); lastSocket().receive({ type: 'queue' }); });
    fireEvent.click(await screen.findByRole('button', { name: /Ross Customer/ }));
    expect(screen.getByText(/Claim this chat to see the profile/)).toBeTruthy();
    expect(calls.every((c) => c.key === `GET ${CHATS}`)).toBe(true);

    routes[`POST ${CHATS}c1/claim/`] = [200, { ...active, messages }];
    routes[`GET ${CHATS}`] = [200, [{ ...active, lastMessage: messages[0] }]];
    routes[`GET ${CHATS}c1/`] = [200, { ...active, messages }];
    routes[`GET ${CHATS}c1/context/`] = [200, {
      isGuest: false,
      customer: { id: 1, name: 'Ross Customer', email: 'customer@demo.com', homeAddress: 'Kadıköy' },
      orders: [{ id: 55, status: 'in_transit', total: '8400.00', createdAt: at, items: [{ productName: 'Oud Royale', quantity: 2 }] }],
      cart: { items: [{ productId: 7, name: 'Nuit', quantity: 1, unitPrice: '3450.00' }], itemCount: 1, total: '3450.00' },
      wishlist: [{ productId: 3, name: 'Velours de Rose', price: '2890.00' }],
    }];
    fireEvent.click(screen.getByRole('button', { name: 'Claim chat' }));
    expect(await screen.findByText('customer@demo.com')).toBeTruthy();
    for (const text of ['#55', 'In transit', '2× Oud Royale', '1× Nuit', 'Velours de Rose']) expect(screen.getByText(text)).toBeTruthy();
    expect(lastSocket().url).toContain('/ws/chat/conversations/c1/');
  });

  it('shows the message when another agent was faster', async () => {
    auth.user = { id: 4, name: 'Joey Support', role: 'support_agent' };
    routes[`GET ${CHATS}`] = [200, [{ ...chat(), lastMessage: message(1, 'customer', 'Hello') }]];
    routes[`POST ${CHATS}c1/claim/`] = [409, { message: 'Another agent already took this chat.' }];
    render(<SupportDashboard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Claim' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Another agent already took this chat.');
  });
});

describe('chat socket', () => {
  it('reconnects after a drop, asks for a reload, and does not resend a message by itself', async () => {
    vi.useFakeTimers();
    const onEvent = vi.fn();
    const socket = openChatSocket('/ws/x/', { onEvent });
    lastSocket().open();
    const sending = expect(socket.send('Hi')).rejects.toThrow(/connection was lost/);
    lastSocket().drop();
    await sending;
    await vi.advanceTimersByTimeAsync(1000);
    expect(FakeSocket.all.length).toBe(2);
    lastSocket().open();
    expect(onEvent.mock.calls.filter(([e]) => e.type === 'ready')).toHaveLength(2);
    expect(lastSocket().sent).toEqual([{ type: 'auth' }]);
    socket.close();
  });

  it('sends a message written while connecting, and gives up after a while without a connection', async () => {
    vi.useFakeTimers();
    const socket = openChatSocket('/ws/x/', { onEvent: () => {} });
    const sending = expect(socket.send('Early')).rejects.toThrow(/No connection/);
    expect(lastSocket().sent).toEqual([]);
    lastSocket().open();
    expect(lastSocket().sent[1]).toEqual({ type: 'message', text: 'Early', ref: '1' });
    await vi.advanceTimersByTimeAsync(10000);
    await sending;
    socket.close();
  });

  it('renews an expired login and reconnects at once', async () => {
    setAccessToken('old');
    sessionStorage.setItem('ml_session', JSON.stringify({ refreshToken: 'r1' }));
    routes['POST /api/auth/refresh/'] = [200, { access: 'new', refresh: 'r2' }];
    const socket = openChatSocket('/ws/x/', { onEvent: () => {} });
    await lastSocket().drop(4401);
    expect(getAccessToken()).toBe('new');
    lastSocket().onopen();
    expect(lastSocket().sent[0]).toEqual({ type: 'auth', token: 'new' });
    socket.close();
  });
});
