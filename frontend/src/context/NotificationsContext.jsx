import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { useAuth } from './AuthContext';
import { ROLES } from '../constants/roles';
import * as api from '../api/notificationsApi';

const NotificationsContext = createContext(null);

export function NotificationsProvider({ children }) {
  const { user } = useAuth();
  return (
    <NotificationsStore key={`${user?.role}:${user?.id}`} enabled={user?.role === ROLES.CUSTOMER}>
      {children}
    </NotificationsStore>
  );
}

function NotificationsStore({ enabled, children }) {
  const [notifications, setNotifications] = useState([]);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState('');
  const revision = useRef(0);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    if (!enabled) return;
    const current = ++revision.current;
    setLoading(true);
    try {
      const data = await api.getNotifications();
      if (alive.current && current === revision.current) {
        setNotifications(data);
        setError('');
      }
    } catch (e) {
      if (alive.current && current === revision.current) setError(e.message || 'Could not load notifications.');
    } finally {
      if (alive.current && current === revision.current) setLoading(false);
    }
  }, [enabled]);

  useEffect(() => {
    alive.current = true;
    if (!enabled) return () => { alive.current = false; };
    refresh();
    const onFocus = () => { if (!document.hidden) refresh(); };
    const timer = setInterval(onFocus, 30_000);
    window.addEventListener('focus', onFocus);
    return () => {
      alive.current = false;
      ++revision.current;
      clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [enabled, refresh]);

  const markAllRead = async () => {
    if (!enabled) return;
    const knownIds = new Set(notifications.map((note) => note.id));
    await api.markAllNotificationsRead();
    if (!alive.current) return;
    ++revision.current;
    setLoading(false);
    setNotifications((list) => list.map((note) => knownIds.has(note.id) ? { ...note, read: true } : note));
  };

  return (
    <NotificationsContext.Provider value={{ notifications, loading, error, refresh, markAllRead,
      unreadCount: notifications.filter((note) => !note.read).length }}>
      {children}
    </NotificationsContext.Provider>
  );
}

export const useNotifications = () => useContext(NotificationsContext);
