// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { NotificationsProvider } from '../context/NotificationsContext';
import NotificationsPage from '../pages/NotificationsPage';
import Navbar from '../components/Navbar';
import * as api from '../api/notificationsApi';

const auth = vi.hoisted(() => ({ user: { id: 1, name: 'Ada Customer', role: 'customer' } }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({
  user: auth.user, isAuthenticated: !!auth.user, logout: vi.fn(),
  hasRole: (...roles) => !!auth.user && roles.includes(auth.user.role),
}) }));
vi.mock('../context/CartContext', () => ({ useCart: () => ({ count: 0 }) }));
vi.mock('../api/notificationsApi', () => ({
  getNotifications: vi.fn(), markAllNotificationsRead: vi.fn(),
}));

const notes = [
  { id: 1, productId: 7, message: 'Your wishlist perfume is now 20% off.', read: false, createdAt: '2026-12-04T10:00:00Z' },
  { id: 2, productId: null, message: 'Your refund was approved: 500 TL.', read: true, createdAt: '2026-12-03T10:00:00Z' },
];
const app = () => (
  <MemoryRouter><NotificationsProvider><Navbar /><NotificationsPage /></NotificationsProvider></MemoryRouter>
);
beforeEach(() => {
  vi.resetAllMocks();
  auth.user = { id: 1, name: 'Ada Customer', role: 'customer' };
  api.getNotifications.mockResolvedValue(notes);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });


it('updates the unread filter and badge after marking all as read', async () => {
  api.markAllNotificationsRead.mockResolvedValue({});
  render(app());
  fireEvent.click(await screen.findByRole('button', { name: 'Unread (1)' }));
  expect(screen.queryByText(notes[1].message)).toBeNull();
  fireEvent.click(await screen.findByRole('button', { name: 'Mark all as read' }));
  expect(await screen.findByText('You have no unread notifications.')).toBeTruthy();
  expect(api.markAllNotificationsRead).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Mark all as read' }).disabled).toBe(true);
});


it('clears the previous account and ignores its late response after switching accounts', async () => {
  let resolveOld;
  api.getNotifications.mockReturnValueOnce(new Promise((resolve) => { resolveOld = resolve; }));
  const view = render(app());
  auth.user = { id: 2, name: 'Other Customer', role: 'customer' };
  api.getNotifications.mockResolvedValue([]);
  view.rerender(app());
  await screen.findByText(/No notifications yet/);
  await act(async () => { resolveOld(notes); });
  expect(screen.queryByText(notes[0].message)).toBeNull();
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
  auth.user = null;
  view.rerender(app());
  expect(screen.queryByRole('link', { name: /Notifications,/ })).toBeNull();
  expect(api.getNotifications).toHaveBeenCalledTimes(2);
});
