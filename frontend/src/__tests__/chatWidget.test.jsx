// @vitest-environment jsdom
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import ChatWidget from '../components/chat/ChatWidget';
import SupportDashboard from '../pages/admin/SupportDashboard';
import { validateAttachment, MAX_ATTACHMENT_MB, claimConversation, sendChatMessage, listConversations } from '../api/chatApi';
import { chatServer } from '../mocks/chatServer';

// Live support chat (Requirement 13): the customer widget on every page and the support
// agent inbox (queue, claim, reply, close, customer details).

const auth = vi.hoisted(() => ({ user: null }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: auth.user }) }));
vi.mock('../context/CartContext', () => ({
  useCart: () => ({ items: [{ productId: 7, name: 'Oud Royale', quantity: 2, price: 4200, stock: 5 }] }),
}));
vi.mock('../context/WishlistContext', () => ({ useWishlist: () => ({ items: [{ id: 3, name: 'Velours de Rose', price: 2890 }] }) }));
vi.mock('../api/ordersApi', () => ({
  getOrders: async () => [{ id: 55, status: 'in_transit', total: '8400.00', createdAt: '2026-12-01T10:00:00Z', items: [] }],
}));

const ross = { id: 1, name: 'Ross Customer', email: 'customer@demo.com', role: 'customer' };
const joey = { id: 4, name: 'Joey Support', email: 'support@demo.com', role: 'support_agent' };

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(async (_url, options) => ({
    ok: true, status: 201,
    json: async () => ({
      id: crypto.randomUUID(), status: 'waiting', messages: [], agent: null,
      customer: auth.user, guestLabel: JSON.parse(options.body).guestLabel,
      guestToken: auth.user ? undefined : 'secret-guest-token',
    }),
  })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  cleanup();
  localStorage.clear();
  auth.user = null;
});

const openWidget = () => fireEvent.click(screen.getByRole('button', { name: 'Open live chat' }));
const type = (text) => {
  fireEvent.change(screen.getByLabelText('Message'), { target: { value: text } });
  fireEvent.click(screen.getByRole('button', { name: 'Send message' }));
};
const newestConversation = async () => (await listConversations()).at(-1);

describe('ChatWidget (customer side)', () => {
  it('shows only the launcher until it is clicked, then opens the panel', () => {
    render(<ChatWidget />);
    expect(screen.queryByRole('dialog')).toBeNull();
    openWidget();
    expect(screen.getByRole('dialog', { name: 'Live support chat' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close chat' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('starts a guest conversation in the queue and shows the agent reply live', async () => {
    render(<ChatWidget />);
    openWidget();
    type('Do you ship abroad?');
    expect(await screen.findByText('Do you ship abroad?')).toBeTruthy();
    expect(screen.getByText('Waiting for an advisor to join…')).toBeTruthy();

    const conversation = await newestConversation();
    expect(fetch).toHaveBeenCalledWith('/api/chat/conversations/', expect.objectContaining({ method: 'POST' }));
    expect(sessionStorage.getItem('ml_chat_token:' + conversation.id)).toBe('secret-guest-token');
    expect(localStorage.getItem('ml_chat_db')).not.toContain('secret-guest-token');
    expect(conversation.status).toBe('waiting');
    expect(conversation.customer).toBeNull();
    expect(conversation.context).toBeNull();

    await act(async () => {
      await claimConversation(conversation.id, { id: 4, name: 'Joey Support' });
      await sendChatMessage(conversation.id, 'agent', { text: 'Yes, worldwide!' });
    });
    expect(screen.getByText('Joey Support joined the chat')).toBeTruthy();
    expect(screen.getByText('Yes, worldwide!')).toBeTruthy();
    expect(screen.getByText('Support Advisor · Online')).toBeTruthy();
  });

  it('links the profile, cart, wishlist and orders of a logged-in customer', async () => {
    auth.user = ross;
    render(<ChatWidget />);
    openWidget();
    fireEvent.click(screen.getByRole('button', { name: 'Where is my order?' }));
    await screen.findByText('Where is my order?');
    const { customer, context } = await newestConversation();
    expect(fetch.mock.calls[0][1].body).toBe('{}');
    expect(customer).toMatchObject({ id: 1, name: 'Ross Customer', email: 'customer@demo.com' });
    expect(context.cart).toEqual([{ productId: 7, name: 'Oud Royale', quantity: 2, price: 4200 }]);
    expect(context.wishlist).toEqual([{ id: 3, name: 'Velours de Rose', price: 2890 }]);
    expect(context.orders[0].id).toBe(55);
  });

  it('keeps the conversation after a reload', async () => {
    const { unmount } = render(<ChatWidget />);
    openWidget();
    type('Hello there');
    await screen.findByText('Hello there');
    unmount();
    render(<ChatWidget />);
    openWidget();
    expect(await screen.findByText('Hello there')).toBeTruthy();
  });

  it('lets the customer end the chat and start a new one', async () => {
    render(<ChatWidget />);
    openWidget();
    type('Quick question');
    await screen.findByText('Quick question');
    fireEvent.click(screen.getByRole('button', { name: 'End chat' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Start a new chat' }));
    expect(screen.queryByText('Quick question')).toBeNull();
    expect(screen.getByLabelText('Message')).toBeTruthy();
  });

  it('is hidden for staff roles', () => {
    auth.user = joey;
    render(<ChatWidget />);
    expect(screen.queryByRole('button', { name: 'Open live chat' })).toBeNull();
  });
});

describe('SupportDashboard (agent side)', () => {
  const queue = () => screen.getByRole('complementary', { name: 'Conversations' });

  it('lists waiting chats oldest first and shows guest vs customer', async () => {
    auth.user = joey;
    render(<SupportDashboard />);
    const items = await within(queue()).findAllByRole('button', { name: /Ross Customer|Guest 4821/ });
    expect(items.map((b) => b.textContent)).toEqual([expect.stringContaining('Ross Customer'), expect.stringContaining('Guest 4821')]);
    expect(screen.getByText(/2 customers are waiting/)).toBeTruthy();
  });

  it('shows the customer details: profile, orders with delivery status, cart and wishlist', async () => {
    auth.user = joey;
    render(<SupportDashboard />);
    fireEvent.click(await within(queue()).findByRole('button', { name: /Ross Customer/ }));
    const info = screen.getByRole('complementary', { name: 'Customer details' });
    expect(within(info).getByText('customer@demo.com')).toBeTruthy();
    expect(within(info).getByText('#1042')).toBeTruthy();
    expect(within(info).getByText('In transit')).toBeTruthy();
    expect(within(info).getByText('1× Velours de Rose')).toBeTruthy();
    expect(within(info).getByText('Cèdre Blanc')).toBeTruthy();
  });

  it('claims a chat, replies and closes it', async () => {
    auth.user = joey;
    render(<SupportDashboard />);
    await within(queue()).findByRole('button', { name: /Guest 4821/ });
    const claimButtons = within(queue()).getAllByRole('button', { name: 'Claim' });
    fireEvent.click(claimButtons[1]);

    expect(await screen.findByText('Joey Support joined the chat')).toBeTruthy();
    expect(within(info()).getByText(/not logged in/)).toBeTruthy();
    type('Yes, 2-3 business days to Izmir.');
    await waitFor(() => expect(chatServer.get('demo-guest').messages.at(-1).text).toBe('Yes, 2-3 business days to Izmir.'));

    fireEvent.click(screen.getByRole('button', { name: 'Close chat' }));
    await waitFor(() => expect(chatServer.get('demo-guest').status).toBe('closed'));
    expect(screen.getByText(/This chat is closed/)).toBeTruthy();

    function info() { return screen.getByRole('complementary', { name: 'Customer details' }); }
  });

  it('does not let a second agent take a chat that is already claimed', async () => {
    await claimConversation('demo-ross', { id: 99, name: 'Other Agent' });
    await expect(claimConversation('demo-ross', { id: 4, name: 'Joey Support' })).rejects.toThrow(/already took/);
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
