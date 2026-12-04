// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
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

it('shows notification messages and the unread count without per-card actions', async () => {
  render(app());
  expect(await screen.findByText(notes[0].message)).toBeTruthy();
  expect(screen.getByText(notes[1].message)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Notifications, 1 unread' })).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'View product' })).toBeNull();
  expect(screen.queryByRole('link', { name: 'My orders' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Mark as read' })).toBeNull();
});

it('updates the unread filter and badge after marking all as read', async () => {
  api.markAllNotificationsRead.mockResolvedValue({});
  render(app());
  fireEvent.click(await screen.findByRole('button', { name: 'Unread (1)' }));
  expect(screen.queryByText(notes[1].message)).toBeNull();
  fireEvent.click(await screen.findByRole('button', { name: 'Mark all as read' }));
  expect(await screen.findByText('You have no unread notifications.')).toBeTruthy();
  expect(api.markAllNotificationsRead).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
});

it('marks all notifications read after the server confirms', async () => {
  api.markAllNotificationsRead.mockResolvedValue({});
  render(app());
  await screen.findByText(notes[0].message);
  fireEvent.click(screen.getByRole('button', { name: 'Mark all as read' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Mark all as read' }).disabled).toBe(true));
  expect(api.markAllNotificationsRead).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
});

it('preserves unread state and offers retry when a read request fails', async () => {
  api.markAllNotificationsRead.mockRejectedValue(new Error('Network unavailable'));
  render(app());
  await screen.findByText(notes[0].message);
  fireEvent.click(screen.getByRole('button', { name: 'Mark all as read' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Network unavailable');
  expect(screen.getByRole('link', { name: 'Notifications, 1 unread' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Mark all as read' }).disabled).toBe(false);
});

it('retries a failed initial load', async () => {
  api.getNotifications.mockRejectedValueOnce(new Error('Server unavailable'));
  render(app());
  expect((await screen.findByRole('alert')).textContent).toBe('Server unavailable');
  fireEvent.click(screen.getByRole('button', { name: 'Refresh notifications' }));
  expect(await screen.findByText(notes[0].message)).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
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

it('does not fetch notifications for staff or guests', () => {
  auth.user = { id: 3, name: 'Product Manager', role: 'product_manager' };
  const view = render(app());
  expect(api.getNotifications).not.toHaveBeenCalled();
  auth.user = null;
  view.rerender(app());
  expect(api.getNotifications).not.toHaveBeenCalled();
});

it('keeps a successful read when an older refresh finishes later', async () => {
  api.markAllNotificationsRead.mockResolvedValue({});
  render(app());
  await screen.findByText(notes[0].message);
  let resolveRefresh;
  api.getNotifications.mockReturnValueOnce(new Promise((resolve) => { resolveRefresh = resolve; }));
  fireEvent.click(screen.getByRole('button', { name: 'Refresh notifications' }));
  fireEvent.click(screen.getByRole('button', { name: 'Mark all as read' }));
  await screen.findByRole('link', { name: 'Notifications, 0 unread' });
  await act(async () => { resolveRefresh(notes); });
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
});

it('renders untrusted notification content as text', async () => {
  const message = '<img src=x onerror=alert(1)><script>alert(1)</script>';
  api.getNotifications.mockResolvedValue([{ ...notes[0], message }]);
  render(app());
  const text = await screen.findByText(message);
  expect(text.querySelector('script, img')).toBeNull();
});

it('fetches new notifications on the polling interval and when the window regains focus', async () => {
  vi.useFakeTimers();
  api.getNotifications.mockResolvedValueOnce([]).mockResolvedValue(notes);
  render(app());
  await act(async () => {});
  expect(screen.getByRole('link', { name: 'Notifications, 0 unread' })).toBeTruthy();
  await act(async () => { vi.advanceTimersByTime(30_000); });
  expect(screen.getByText(notes[0].message)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Notifications, 1 unread' })).toBeTruthy();
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(api.getNotifications).toHaveBeenCalledTimes(3);
});

it('uses the existing notification API endpoints', async () => {
  const actual = await vi.importActual('../api/notificationsApi');
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
  vi.stubGlobal('fetch', fetch);
  await actual.getNotifications();
  await actual.markAllNotificationsRead();
  expect(fetch.mock.calls.map(([url, init]) => [url, init.method])).toEqual([
    ['/api/notifications/', 'GET'], ['/api/notifications/read-all/', 'POST'],
  ]);
});
