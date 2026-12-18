import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { STAFF_ROLES } from '../../constants/roles';
import { openChatConnection, validateAttachment, MAX_ATTACHMENT_MB } from '../../api/chatApi';
import './ChatWidget.css';

// Live support chat (Requirement 13): a launcher in the bottom-right corner that opens a
// chat panel. Guests and customers can use it; the history survives a page reload.

const STORAGE_KEY = 'ml_chat';
const QUICK_REPLIES = ['Where is my order?', 'I want to return an item', 'Recommend me a scent'];

const loadHistory = () => {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? []; } catch { return []; }
};

const formatTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const formatSize = (bytes) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`);

function ChatIcon() {
  return (
    <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.6A8 8 0 1 1 21 12Z" />
      <path d="M9.5 12h.01M13 12h.01M16.5 12h.01" strokeWidth="2.4" />
    </svg>
  );
}

function CloseIcon({ size = 22 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

function Attachment({ file }) {
  const isImage = file.type.startsWith('image/');
  const isVideo = file.type.startsWith('video/');
  if (file.url && isImage) return <img className="chat-msg__image" src={file.url} alt={file.name} />;
  if (file.url && isVideo) return <video className="chat-msg__image" src={file.url} controls />;
  return (
    <a className="chat-msg__file" href={file.url} target="_blank" rel="noreferrer" download={file.name}>
      <span className="chat-msg__file-icon" aria-hidden="true">{isImage ? 'IMG' : isVideo ? 'VID' : 'PDF'}</span>
      <span className="chat-msg__file-meta">
        <strong>{file.name}</strong>
        <span>{formatSize(file.size)}</span>
      </span>
    </a>
  );
}

export default function ChatWidget() {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState(loadHistory);
  const [draft, setDraft] = useState('');
  const [attachment, setAttachment] = useState(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState({ state: 'idle' });
  const [typing, setTyping] = useState(false);
  const [unread, setUnread] = useState(0);

  const connection = useRef(null);
  const openRef = useRef(open);
  const listRef = useRef(null);
  const inputRef = useRef(null);
  const fileRef = useRef(null);

  openRef.current = open;

  // Keep the conversation after a reload; attachment preview URLs only live in this tab.
  useEffect(() => {
    const stored = messages.map(({ attachment: a, ...m }) => (a ? { ...m, attachment: { ...a, url: undefined } } : m));
    localStorage.setItem(STORAGE_KEY, JSON.stringify(stored));
  }, [messages]);

  // Connect the first time the panel is opened.
  useEffect(() => {
    if (!open || connection.current) return;
    connection.current = openChatConnection({
      onStatus: setStatus,
      onTyping: setTyping,
      onMessage: (m) => {
        setMessages((list) => [...list, m]);
        if (!openRef.current) setUnread((n) => n + 1);
      },
    });
  }, [open]);

  useEffect(() => () => connection.current?.close(), []);

  useEffect(() => {
    if (!open) return;
    setUnread(0);
    inputRef.current?.focus();
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [messages, typing, open]);

  // Staff have their own support dashboard; the widget is for guests and customers.
  if (user && STAFF_ROLES.includes(user.role)) return null;

  const connected = status.state === 'connected';

  const send = (text = draft) => {
    const body = text.trim();
    if ((!body && !attachment) || !connected) return;
    const message = {
      id: crypto.randomUUID(),
      from: 'me',
      text: body,
      sentAt: new Date().toISOString(),
      ...(attachment && { attachment }),
    };
    setMessages((list) => [...list, message]);
    connection.current.send({ text: body, attachment });
    setDraft('');
    setAttachment(null);
    setError('');
    inputRef.current?.focus();
  };

  const pickFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const problem = validateAttachment(file);
    if (problem) { setError(problem); return; }
    setError('');
    setAttachment({ name: file.name, type: file.type, size: file.size, url: URL.createObjectURL(file) });
  };

  const endChat = () => {
    connection.current?.close();
    connection.current = null;
    setMessages([]);
    setTyping(false);
    setStatus({ state: 'idle' });
    setOpen(false);
  };

  const firstName = user?.name?.split(' ')[0];

  return (
    <div className="chat">
      {open && (
        <section className="chat-panel" role="dialog" aria-label="Live support chat">
          <header className="chat-panel__head">
            <div className="chat-panel__agent">
              <span className="chat-panel__avatar" aria-hidden="true">
                {connected ? status.agent.name[0] : 'ML'}
                <span className={`chat-panel__dot chat-panel__dot--${status.state}`} />
              </span>
              <div>
                <p className="chat-panel__title">{connected ? status.agent.name : 'Maison Lumière'}</p>
                <p className="chat-panel__status">
                  {connected ? `${status.agent.role} · Online` : 'Connecting you to an advisor…'}
                </p>
              </div>
            </div>
            <div className="chat-panel__tools">
              {messages.length > 0 && (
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
              <p className="chat-intro__text">Ask about orders, returns or finding your signature scent. We usually reply within a minute.</p>
            </div>

            {messages.map((m) => (
              <div key={m.id} className={`chat-msg chat-msg--${m.from}`}>
                <div className="chat-msg__bubble">
                  {m.attachment && <Attachment file={m.attachment} />}
                  {m.text && <p>{m.text}</p>}
                </div>
                <time className="chat-msg__time" dateTime={m.sentAt}>{formatTime(m.sentAt)}</time>
              </div>
            ))}

            {typing && (
              <div className="chat-msg chat-msg--agent" aria-label="Advisor is typing">
                <div className="chat-msg__bubble chat-typing"><span /><span /><span /></div>
              </div>
            )}

            {messages.length === 0 && connected && (
              <div className="chat-quick">
                {QUICK_REPLIES.map((q) => (
                  <button key={q} type="button" className="chat-quick__btn" onClick={() => send(q)}>{q}</button>
                ))}
              </div>
            )}
          </div>

          <form className="chat-panel__foot" onSubmit={(e) => { e.preventDefault(); send(); }}>
            {error && <p className="chat-panel__error" role="alert">{error}</p>}
            {attachment && (
              <div className="chat-pending">
                <span className="chat-pending__name">{attachment.name}</span>
                <span className="chat-pending__size">{formatSize(attachment.size)}</span>
                <button type="button" className="chat-pending__remove" onClick={() => setAttachment(null)} aria-label="Remove attachment">
                  <CloseIcon size={14} />
                </button>
              </div>
            )}
            <div className="chat-compose">
              <button
                type="button"
                className="chat-compose__attach"
                onClick={() => fileRef.current?.click()}
                disabled={!connected}
                aria-label="Attach a file"
                title={`PDF, image or video, up to ${MAX_ATTACHMENT_MB} MB`}
              >
                <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9" />
                </svg>
              </button>
              <input ref={fileRef} type="file" accept="application/pdf,image/*,video/*" hidden onChange={pickFile} />
              <textarea
                ref={inputRef}
                className="chat-compose__input"
                rows={1}
                placeholder={connected ? 'Write a message…' : 'Connecting…'}
                value={draft}
                disabled={!connected}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
                aria-label="Message"
              />
              <button type="submit" className="chat-compose__send" disabled={!connected || (!draft.trim() && !attachment)} aria-label="Send message">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M5 12h14M13 6l6 6-6 6" />
                </svg>
              </button>
            </div>
          </form>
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
