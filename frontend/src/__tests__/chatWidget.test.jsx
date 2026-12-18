// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import ChatWidget from '../components/chat/ChatWidget';
import { validateAttachment, MAX_ATTACHMENT_MB } from '../api/chatApi';

// Live support chat widget (Requirement 13): launcher, sending messages, agent reply,
// history kept after reload, staff do not see it, attachment checks.

const auth = vi.hoisted(() => ({ user: null }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: auth.user }) }));

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  localStorage.clear();
  auth.user = null;
});

const openAndConnect = () => {
  fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
  act(() => { vi.advanceTimersByTime(1000); });
};

describe('ChatWidget', () => {
  it('shows only the launcher until it is clicked, then opens the panel', () => {
    render(<ChatWidget />);
    expect(screen.queryByRole('dialog')).toBeNull();
    openAndConnect();
    expect(screen.getByRole('dialog', { name: 'Live support chat' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close chat' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('sends a message and shows the advisor reply', () => {
    render(<ChatWidget />);
    openAndConnect();
    fireEvent.change(screen.getByLabelText('Message'), { target: { value: 'Where is my order?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
    expect(screen.getByText('Where is my order?')).toBeTruthy();
    act(() => { vi.advanceTimersByTime(2000); });
    expect(screen.getByText(/share your order number/)).toBeTruthy();
  });

  it('keeps the conversation after a reload', () => {
    const { unmount } = render(<ChatWidget />);
    openAndConnect();
    fireEvent.click(screen.getByRole('button', { name: 'Recommend me a scent' }));
    unmount();
    render(<ChatWidget />);
    fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
    expect(screen.getByText('Recommend me a scent')).toBeTruthy();
  });

  it('is hidden for staff roles', () => {
    auth.user = { name: 'Sam Support', role: 'support_agent' };
    render(<ChatWidget />);
    expect(screen.queryByRole('button', { name: 'Open live chat' })).toBeNull();
  });
});

describe('validateAttachment', () => {
  it('accepts PDF, image and video files under the size limit', () => {
    expect(validateAttachment({ type: 'application/pdf', size: 1000 })).toBeNull();
    expect(validateAttachment({ type: 'image/png', size: 1000 })).toBeNull();
    expect(validateAttachment({ type: 'video/mp4', size: 1000 })).toBeNull();
  });

  it('rejects other file types and files that are too large', () => {
    expect(validateAttachment({ type: 'application/zip', size: 1000 })).toMatch(/Only PDF/);
    expect(validateAttachment({ type: 'image/png', size: (MAX_ATTACHMENT_MB + 1) * 1024 * 1024 })).toMatch(/smaller than/);
  });
});
