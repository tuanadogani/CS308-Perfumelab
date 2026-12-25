// WebSocket connection of the live chat. Protocol: backend/chat/consumers.py.
// Logs in with the first message, reconnects by itself, and matches each sent message
// with the server's answer through `ref`.
import { ApiError, getAccessToken, renewSession, wsUrl } from './client';

const BAD_LOGIN = 4401; // expired token: renew it and reconnect
const NO_ACCESS = 4404; // not this user's chat: reconnecting would not help
const SEND_TIMEOUT_MS = 10000;
const MAX_RETRY_MS = 15000;

/**
 * onEvent(event) gets every server event, plus { type: 'ready' } after each (re)connection:
 * reload then, because events may have been missed while the connection was down.
 * It gets { type: 'denied' } when this user may not open the chat.
 */
export function openChatSocket(path, { guestToken = null, onEvent }) {
  let ws = null;
  let ready = false;
  let closed = false;
  let retries = 0;
  let timer = null;
  let nextRef = 1;
  const pending = new Map(); // ref -> { text, resolve, reject, timeout, sent }

  const transmit = (ref) => {
    const item = pending.get(ref);
    item.sent = true;
    ws.send(JSON.stringify({ type: 'message', text: item.text, ref }));
  };

  const settle = (ref, action) => {
    const item = pending.get(ref);
    if (!item) return;
    clearTimeout(item.timeout);
    pending.delete(ref);
    action(item);
  };
  const failAll = (message, onlySent = false) => [...pending].forEach(([ref, item]) => {
    if (item.sent || !onlySent) settle(ref, (i) => i.reject(new ApiError(message)));
  });

  const connect = () => {
    if (closed) return;
    ws = new WebSocket(wsUrl(path));
    const token = getAccessToken();
    ws.onopen = () => ws.send(JSON.stringify({
      type: 'auth', ...(token && { token }), ...(guestToken && { guestToken }),
    }));
    ws.onmessage = ({ data }) => {
      const event = JSON.parse(data);
      if (event.type === 'ready') {
        ready = true;
        retries = 0;
        [...pending.keys()].forEach(transmit); // written while connecting
      }
      if (event.type === 'sent') settle(event.ref, (i) => i.resolve(event.message));
      else if (event.type === 'error') settle(event.ref, (i) => i.reject(new ApiError(event.message)));
      else onEvent(event);
    };
    ws.onclose = async ({ code }) => {
      ready = false;
      if (closed) return;
      // Not resent automatically: the server may have saved it before the connection dropped.
      failAll('The connection was lost. Check the chat and try again.', true);
      if (code === NO_ACCESS) {
        closed = true;
        failAll('This chat is not available.');
        onEvent({ type: 'denied' });
        return;
      }
      if (code === BAD_LOGIN && getAccessToken()) {
        const renewed = await renewSession().then(() => true, () => false);
        if (closed) return;
        if (renewed && retries === 0) { retries += 1; connect(); return; }
      }
      timer = setTimeout(connect, Math.min(1000 * 2 ** retries, MAX_RETRY_MS));
      retries += 1;
    };
  };
  connect();

  return {
    send: (text) => new Promise((resolve, reject) => {
      if (closed) { reject(new ApiError('This chat is not available.')); return; }
      const ref = String(nextRef++);
      const timeout = setTimeout(
        () => settle(ref, (i) => i.reject(new ApiError('No connection to the chat. Please try again.'))), SEND_TIMEOUT_MS,
      );
      pending.set(ref, { text, resolve, reject, timeout, sent: false });
      if (ready) transmit(ref);
    }),
    close: () => {
      closed = true;
      clearTimeout(timer);
      failAll('The chat was closed.');
      ws?.close();
    },
  };
}
