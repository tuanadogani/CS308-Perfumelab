import { useState } from 'react';
import { useNotifications } from '../context/NotificationsContext';
import '../styles/notifications.css';

export default function NotificationsPage() {
  const { notifications, unreadCount, loading, error, refresh, markAllRead } = useNotifications();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [busy, setBusy] = useState(null);
  const [actionError, setActionError] = useState('');
  const shown = unreadOnly ? notifications.filter((note) => !note.read) : notifications;

  const run = async (id, action) => {
    setBusy(id); setActionError('');
    try { await action(); } catch (e) { setActionError(e.message || 'Could not update notifications.'); }
    finally { setBusy(null); }
  };

  return (
    <div className="container section notifications">
      <p className="eyebrow">My account</p>
      <h1>Notifications</h1>
      <p className="muted">Wishlist offers and refund updates, all in one place.</p>
      <div className="toolbar">
        <div className="chips" role="group" aria-label="Filter notifications">
          <button className={`chip${!unreadOnly ? ' active' : ''}`} aria-pressed={!unreadOnly} onClick={() => setUnreadOnly(false)}>All</button>
          <button className={`chip${unreadOnly ? ' active' : ''}`} aria-pressed={unreadOnly} onClick={() => setUnreadOnly(true)}>Unread ({unreadCount})</button>
        </div>
        <button className="link-btn" disabled={loading} onClick={() => { setActionError(''); refresh(); }}>Refresh notifications</button>
        <button className="btn btn-ghost" disabled={!unreadCount || busy !== null}
          onClick={() => run('all', markAllRead)}>{busy === 'all' ? 'Saving…' : 'Mark all as read'}</button>
      </div>
      {(error || actionError) && <p className="form-error" role="alert">{actionError || error}</p>}
      {loading && !notifications.length && <p className="muted" role="status">Loading notifications…</p>}
      {!loading && !error && shown.length === 0 && (
        <div className="empty">{unreadOnly ? 'You have no unread notifications.' : 'No notifications yet. Wishlist offers and refund updates will appear here.'}</div>
      )}
      <ul className="notifications__list">
        {shown.map((note) => (
          <li key={note.id} className={`notification${note.read ? '' : ' notification--unread'}`}>
            <div className="notification__body">
              <span className={`badge ${note.read ? 'badge-in' : 'badge-low'}`}>{note.read ? 'Read' : 'Unread'}</span>
              <p className="notification__message">{note.message}</p>
              <time className="muted small" dateTime={note.createdAt}>{new Date(note.createdAt).toLocaleString('en-GB')}</time>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
