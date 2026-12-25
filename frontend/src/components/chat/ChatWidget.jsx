import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { ROLES, STAFF_ROLES } from '../../constants/roles';
import { startConversation, closeConversation, savedConversationId, forgetConversation, SEEN_KEY } from '../../api/chatApi';
import { useConversation } from './useConversation';
import { ChatMessage, CloseIcon } from './ChatMessage';
import ChatComposer from './ChatComposer';
import './ChatWidget.css';

// Live support chat (Requirement 13): a launcher in the bottom-right corner of every page.
// Guests and customers can start a chat; a support agent claims it from /admin/support.
// For a logged-in customer the server links the profile, cart, wishlist and orders to the chat.

const QUICK_REPLIES = ['Where is my order?', 'I want to return an item', 'Recommend me a scent'];

function ChatIcon() {
  return (
    <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.6A8 8 0 1 1 21 12Z" />
      <path d="M9.5 12h.01M13 12h.01M16.5 12h.01" strokeWidth="2.4" />
    </svg>
  );
}

const STATUS_TEXT = {
  new: 'We usually reply within a few minutes',
  waiting: 'Waiting for an advisor to join…',
  closed: 'This chat has ended',
};

/** A login or logout starts with a fresh widget, so one person never sees another's chat. */
export default function ChatWidget() {
  const { user } = useAuth();
  return <Widget key={user?.id ?? 'guest'} user={user} />;
}

function Widget({ user }) {
  const [open, setOpen] = useState(false);
  const [conversationId, setConversationId] = useState(savedConversationId);
  const [seen, setSeen] = useState(() => Number(sessionStorage.getItem(SEEN_KEY)) || 0);
  const [busy, setBusy] = useState(false);
  const [quickError, setQuickError] = useState('');
  const listRef = useRef(null);
  const inputRef = useRef(null);

  const isCustomer = user?.role === ROLES.CUSTOMER;
  const isStaff = !!user && STAFF_ROLES.includes(user.role);

  const reset = () => {
    forgetConversation();
    setSeen(0);
    setConversationId(null);
  };

  const { conversation, setConversation, send: sendToChat } = useConversation(isStaff ? null : conversationId, {
    from: 'customer', onDenied: reset,
  });

  const messages = conversation?.messages ?? [];
  const fromAgent = messages.filter((m) => m.from !== 'customer').length;
  const unread = open ? 0 : Math.max(0, fromAgent - seen);

  useEffect(() => {
    if (!open) return;
    setSeen(fromAgent);
    sessionStorage.setItem(SEEN_KEY, String(fromAgent));
  }, [open, fromAgent]);

  useEffect(() => {
    if (!open) return undefined;
    inputRef.current?.focus();
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages.length, open]);

  // Staff have their own support screen; the widget is for guests and customers.
  if (isStaff) return null;

  // Errors are shown by the composer.
  const sendMessage = async (payload) => {
    if (conversationId) return sendToChat(payload);
    const customer = isCustomer
      ? { id: user.id, name: user.name, email: user.email, homeAddress: user.homeAddress } : null;
    try {
      await startConversation({ ...payload, customer });
    } finally {
      setConversationId(savedConversationId()); // also when the chat opened but its file was refused
    }
    return undefined;
  };

  const send = async (payload) => {
    setBusy(true);
    setQuickError('');
    try {
      await sendMessage(payload);
    } finally {
      setBusy(false);
    }
  };

  const endChat = () => closeConversation(conversation.id, 'customer').then(setConversation, () => {});

  const status = conversation?.status ?? 'new';
  const agent = status === 'active' ? conversation.agent : null;
  const firstName = user?.name?.split(' ')[0];

  return (
    <div className="chat">
      {open && (
        <section className="chat-panel" role="dialog" aria-label="Live support chat">
          <header className="chat-panel__head">
            <div className="chat-panel__agent">
              <span className="chat-panel__avatar" aria-hidden="true">
                {agent ? agent.name[0] : 'ML'}
                <span className={`chat-panel__dot chat-panel__dot--${status}`} />
              </span>
              <div>
                <p className="chat-panel__title">{agent ? agent.name : 'Maison Lumière Support'}</p>
                <p className="chat-panel__status">{agent ? 'Support Advisor · Online' : STATUS_TEXT[status]}</p>
              </div>
            </div>
            <div className="chat-panel__tools">
              {(status === 'waiting' || status === 'active') && (
                <button type="button" className="chat-panel__end" onClick={endChat}>End chat</button>
              )}
              <button type="button" className="chat-panel__icon-btn" onClick={() => setOpen(false)} aria-label="Minimize chat">
                <CloseIcon size={20} />
              </button>
            </div>
          </header>

          <div className="chat-panel__body" ref={listRef} aria-live="polite">
            <div className="chat-intro">
              <p className="chat-intro__eyebrow">Live Support</p>
              <p className="chat-intro__title">{firstName ? `Hello, ${firstName}.` : 'Hello.'} How can we help?</p>
              <p className="chat-intro__text">
                Ask about orders, returns or finding your signature scent.
                {isCustomer && ' Your orders and cart are shared with the advisor so you do not need to repeat them.'}
              </p>
            </div>

            {messages.map((m) => <ChatMessage key={m.id} message={m} mine={m.from === 'customer'} conversationId={conversation.id} />)}

            {status === 'waiting' && messages.length > 0 && (
              <p className="chat-system">Thanks! An advisor will join this chat shortly.</p>
            )}

            {quickError && <p className="form-error" role="alert">{quickError}</p>}
            {messages.length === 0 && status !== 'closed' && (
              <div className="chat-quick">
                {QUICK_REPLIES.map((q) => (
                  <button key={q} type="button" className="chat-quick__btn" disabled={busy} onClick={() => send({ text: q }).catch((err) => setQuickError(err.message))}>{q}</button>
                ))}
              </div>
            )}
          </div>

          <div className="chat-panel__foot">
            {status === 'closed' ? (
              <button type="button" className="btn btn-dark btn-block" onClick={reset}>Start a new chat</button>
            ) : (
              <ChatComposer ref={inputRef} onSend={send} disabled={busy} />
            )}
          </div>
        </section>
      )}

      <button
        type="button"
        className={`chat-launcher${open ? ' chat-launcher--open' : ''}`}
        onClick={() => setOpen((o) => !o)}
        aria-label={open ? 'Close chat' : 'Open live chat'}
        aria-expanded={open}
      >
        {open ? <CloseIcon /> : <ChatIcon />}
        {!open && unread > 0 && <span className="chat-launcher__badge">{unread}</span>}
      </button>
    </div>
  );
}
