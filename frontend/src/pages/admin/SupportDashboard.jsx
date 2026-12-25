import { useEffect, useMemo, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import {
  listConversations, claimConversation, closeConversation, subscribeToQueue, getCustomerContext,
} from '../../api/chatApi';
import { ChatMessage } from '../../components/chat/ChatMessage';
import ChatComposer from '../../components/chat/ChatComposer';
import { useConversation } from '../../components/chat/useConversation';
import { formatPrice } from '../../utils/format';
import { statusLabel } from '../../utils/orders';
import '../../components/chat/ChatWidget.css';
import '../../styles/support.css';

// Support agent screen (Requirement 13): a queue of active customer chats, claiming one,
// answering in real time with text and attachments, and the customer's details
// (profile, cart, previous orders with delivery status, wishlist) when they are logged in.

const QUEUES = [
  ['waiting', 'Waiting'],
  ['mine', 'My chats'],
  ['closed', 'Closed'],
];

const displayName = (c) => c.customer?.name ?? c.guestLabel ?? 'Guest';
const initials = (name) => name.split(' ').map((p) => p[0]).slice(0, 2).join('').toUpperCase();

function since(iso, now) {
  const minutes = Math.max(0, Math.round((now - new Date(iso)) / 60000));
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours} h` : `${Math.round(hours / 24)} d`;
}

function preview(c) {
  const m = c.lastMessage;
  if (!m) return 'No messages yet';
  const who = m.from === 'agent' ? 'You: ' : '';
  return who + (m.text || `📎 ${m.attachment?.name ?? 'Attachment'}`);
}

export default function SupportDashboard() {
  const { user } = useAuth();
  const agent = useMemo(() => ({ id: user.id, name: user.name }), [user.id, user.name]);
  const [conversations, setConversations] = useState([]);
  const [queue, setQueue] = useState('waiting');
  const [selectedId, setSelectedId] = useState(null);
  const [error, setError] = useState('');
  const [now, setNow] = useState(Date.now());
  const listRef = useRef(null);
  const inputRef = useRef(null);

  // Live list: updates when a customer writes from another tab.
  useEffect(() => {
    const refresh = () => listConversations().then(setConversations, (err) => setError(err.message));
    refresh();
    const tick = setInterval(() => setNow(Date.now()), 30000);
    const unsubscribe = subscribeToQueue(() => { refresh(); setNow(Date.now()); });
    return () => { clearInterval(tick); unsubscribe(); };
  }, []);

  const groups = useMemo(() => {
    const isMine = (c) => c.agent?.id === agent.id;
    return {
      // Oldest first, so whoever has waited longest is served first.
      waiting: conversations.filter((c) => c.status === 'waiting').sort((a, b) => a.createdAt.localeCompare(b.createdAt)),
      mine: conversations.filter((c) => c.status === 'active' && isMine(c)).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)),
      closed: conversations.filter((c) => c.status === 'closed' && isMine(c)).sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)),
    };
  }, [conversations, agent.id]);

  const listed = conversations.find((c) => c.id === selectedId) ?? null;
  const mine = listed?.agent?.id === agent.id;
  // Messages and customer details can only be opened by the agent who claimed the chat.
  const { conversation, setConversation, send } = useConversation(mine ? selectedId : null, { from: 'agent' });
  const selected = mine && conversation?.id === selectedId ? conversation : listed;
  const messages = selected?.messages ?? (selected?.lastMessage ? [selected.lastMessage] : []);

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [selectedId, messages.length]);

  const run = async (fn) => {
    setError('');
    try { await fn(); } catch (err) { setError(err.message); }
    await listConversations().then(setConversations, (err) => setError(err.message));
  };

  const claim = (id) => run(async () => {
    await claimConversation(id, agent);
    setSelectedId(id);
    setQueue('mine');
    setTimeout(() => inputRef.current?.focus(), 0);
  });

  const close = () => run(async () => setConversation(await closeConversation(selected.id, 'agent')));

  const items = groups[queue];

  return (
    <div className="container section support">
      <p className="eyebrow">Admin Panel · Support Agent</p>
      <h1>Support Inbox</h1>
      <p className="muted">Hello {user.name.split(' ')[0]}, {groups.waiting.length
        ? `${groups.waiting.length} ${groups.waiting.length === 1 ? 'customer is' : 'customers are'} waiting for help.`
        : 'no one is waiting right now.'}
      </p>

      {error && <p className="form-error" role="alert">{error}</p>}

      <div className="support__grid">
        {/* Queue */}
        <aside className="support-queue" aria-label="Conversations">
          <nav className="support-queue__tabs" role="tablist">
            {QUEUES.map(([key, label]) => (
              <button key={key} role="tab" aria-selected={queue === key}
                className={`support-queue__tab${queue === key ? ' active' : ''}`} onClick={() => setQueue(key)}>
                {label}
                <span className={`support-queue__count${key === 'waiting' && groups.waiting.length ? ' is-hot' : ''}`}>
                  {groups[key].length}
                </span>
              </button>
            ))}
          </nav>
          <ul className="support-queue__list">
            {items.length === 0 && (
              <li className="support-queue__empty">
                {queue === 'waiting' ? 'The queue is empty.' : queue === 'mine' ? 'Claim a chat from the queue to start.' : 'No closed chats yet.'}
              </li>
            )}
            {items.map((c) => (
              <li key={c.id}>
                <button type="button" className={`support-item${c.id === selectedId ? ' is-selected' : ''}`} onClick={() => setSelectedId(c.id)}>
                  <span className={`support-item__avatar${c.customer ? '' : ' is-guest'}`} aria-hidden="true">{initials(displayName(c))}</span>
                  <span className="support-item__body">
                    <span className="support-item__top">
                      <strong>{displayName(c)}</strong>
                      <span className="support-item__time">{since(c.status === 'waiting' ? c.createdAt : c.updatedAt, now)}</span>
                    </span>
                    <span className="support-item__preview">{preview(c)}</span>
                    <span className="support-item__tags">
                      <span className={`support-tag${c.customer ? ' support-tag--customer' : ''}`}>{c.customer ? 'Customer' : 'Guest'}</span>
                      {c.status === 'closed' && c.agent && <span className="support-tag">{c.agent.id === agent.id ? 'You' : c.agent.name}</span>}
                    </span>
                  </span>
                </button>
                {c.status === 'waiting' && (
                  <button type="button" className="support-item__claim" onClick={() => claim(c.id)}>Claim</button>
                )}
              </li>
            ))}
          </ul>
        </aside>

        {/* Conversation */}
        <section className="support-chat" aria-label="Conversation">
          {!selected ? (
            <div className="support-chat__empty">
              <p className="eyebrow">No chat selected</p>
              <p className="muted">Pick a conversation from the queue. Claim it to reply.</p>
            </div>
          ) : (
            <>
              <header className="support-chat__head">
                <div>
                  <h2>{displayName(selected)}</h2>
                  <p className="muted small">
                    Started {since(selected.createdAt, now) === 'just now' ? 'just now' : `${since(selected.createdAt, now)} ago`}
                    {selected.agent && ` · ${mine ? 'You are' : `${selected.agent.name} is`} handling this chat`}
                  </p>
                </div>
                <div className="support-chat__actions">
                  <span className={`status support-status--${selected.status}`}>{selected.status}</span>
                  {selected.status === 'active' && mine && (
                    <button type="button" className="btn btn-ghost support-chat__close" onClick={close}>Close chat</button>
                  )}
                </div>
              </header>
              <div className="support-chat__body" ref={listRef} aria-live="polite">
                {messages.map((m) => <ChatMessage key={m.id} message={m} mine={m.from === 'agent'} conversationId={selected.id} />)}
              </div>
              <footer className="support-chat__foot">
                {selected.status === 'waiting' && (
                  <div className="support-chat__banner">
                    <span>Claim this chat to see the full conversation and reply. The customer sees your name when you join.</span>
                    <button type="button" className="btn btn-dark" onClick={() => claim(selected.id)}>Claim chat</button>
                  </div>
                )}
                {selected.status === 'active' && mine && (
                  <ChatComposer ref={inputRef} onSend={send} placeholder={`Reply to ${displayName(selected).split(' ')[0]}…`} />
                )}
                {selected.status === 'closed' && <p className="support-chat__note">This chat is closed. The history is kept for reference.</p>}
              </footer>
            </>
          )}
        </section>

        {/* Customer details */}
        <aside className="support-info" aria-label="Customer details">
          {selected ? <CustomerContext key={selected.id} conversation={selected} mine={mine} /> : <p className="muted small">Customer details appear here.</p>}
        </aside>
      </div>
    </div>
  );
}

function CustomerContext({ conversation, mine }) {
  const [details, setDetails] = useState(null);
  const [error, setError] = useState('');
  const { id, customer: linked } = conversation;
  const customerId = linked?.id;

  // Loaded again when the customer writes, so the cart and order status are current.
  const written = conversation.messages?.length ?? 0;
  useEffect(() => {
    if (!mine || !customerId) return undefined;
    let active = true;
    getCustomerContext(id).then(
      (loaded) => { if (active) { setDetails(loaded); setError(''); } },
      (err) => { if (active) setError(err.message); },
    );
    return () => { active = false; };
  }, [id, mine, customerId, written]);

  if (!linked) {
    return (
      <div className="support-info__guest">
        <p className="eyebrow">Guest</p>
        <p className="muted small">This visitor is not logged in, so there are no orders, cart or wishlist to show. Ask for an order number or email if needed.</p>
      </div>
    );
  }
  if (!details) {
    return (
      <div className="support-info__guest">
        <p className="eyebrow">Customer</p>
        <h3>{linked.name}</h3>
        {error ? <p className="form-error" role="alert">{error}</p>
          : <p className="muted small">{mine ? 'Loading details…' : 'Claim this chat to see the profile, orders, cart and wishlist.'}</p>}
      </div>
    );
  }
  const { customer, cart, orders, wishlist } = details;
  const cartTotal = cart.reduce((sum, i) => sum + Number(i.price) * i.quantity, 0);

  return (
    <>
      <section className="support-info__block">
        <p className="eyebrow">Customer</p>
        <h3>{customer.name}</h3>
        <dl className="support-info__profile">
          <dt>Email</dt><dd>{customer.email}</dd>
          {customer.homeAddress && <><dt>Address</dt><dd>{customer.homeAddress}</dd></>}
          {customer.taxId && <><dt>Tax ID</dt><dd>{customer.taxId}</dd></>}
          <dt>Customer ID</dt><dd>#{customer.id}</dd>
        </dl>
      </section>

      <section className="support-info__block">
        <p className="eyebrow">Orders <span className="support-info__count">{orders.length}</span></p>
        {orders.length === 0 ? <p className="muted small">No orders yet.</p> : (
          <ul className="support-info__list">
            {orders.map((o) => (
              <li key={o.id} className="support-order">
                <div className="support-order__top">
                  <strong>#{o.id}</strong>
                  <span className={`status status--${o.status}`}>{statusLabel(o.status)}</span>
                </div>
                <p className="small muted">
                  {new Date(o.createdAt).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}
                  {' · '}{formatPrice(Number(o.total))}
                </p>
                <p className="small">{(o.items ?? []).map((i) => `${i.quantity}× ${i.productName}`).join(', ')}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="support-info__block">
        <p className="eyebrow">Cart <span className="support-info__count">{cart.length}</span></p>
        {cart.length === 0 ? <p className="muted small">The cart is empty.</p> : (
          <ul className="support-info__list">
            {cart.map((i) => (
              <li key={i.productId} className="support-info__row">
                <span>{i.quantity}× {i.name}</span><span>{formatPrice(Number(i.price) * i.quantity)}</span>
              </li>
            ))}
            <li className="support-info__row support-info__total"><span>Total</span><span>{formatPrice(cartTotal)}</span></li>
          </ul>
        )}
      </section>

      <section className="support-info__block">
        <p className="eyebrow">Wishlist <span className="support-info__count">{wishlist.length}</span></p>
        {wishlist.length === 0 ? <p className="muted small">Nothing saved.</p> : (
          <ul className="support-info__list">
            {wishlist.map((p) => (
              <li key={p.id} className="support-info__row"><span>{p.name}</span><span>{formatPrice(Number(p.price))}</span></li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
