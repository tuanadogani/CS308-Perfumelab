import { useCallback, useEffect, useRef, useState } from 'react';
import { connectToConversation, getConversation, sendAttachment } from '../../api/chatApi';

/** Adds messages that are not there yet; the same one can arrive by event, answer and reload. */
function withMessages(conversation, added) {
  const known = new Set(conversation.messages.map((m) => m.id));
  const missing = added.filter((m) => !known.has(m.id));
  if (missing.length === 0) return conversation;
  return { ...conversation, messages: [...conversation.messages, ...missing].sort((a, b) => a.id - b.id) };
}

/**
 * One chat, kept up to date over its WebSocket. Used by the customer widget and the agent screen.
 * `from` is 'customer' or 'agent'.
 * onDenied runs when the chat does not exist or belongs to someone else.
 */
export function useConversation(id, { from, onDenied }) {
  const [conversation, setConversation] = useState(null);
  const connection = useRef(null);
  const denied = useRef(onDenied);
  denied.current = onDenied;

  useEffect(() => {
    setConversation(null);
    if (!id) return undefined;
    let active = true;
    const live = []; // received by event; a reload that started earlier may not contain them

    const reload = () => getConversation(id).then(
      (loaded) => {
        if (!active) return;
        if (loaded) setConversation(withMessages(loaded, live));
        else denied.current?.();
      },
      (err) => { if (active && [401, 403, 404].includes(err.status)) denied.current?.(); },
    );

    const onEvent = (event) => {
      if (!active) return;
      if (event.type === 'ready') reload();
      if (event.type === 'denied') denied.current?.();
      if (event.type === 'message') {
        live.push(event.message);
        setConversation((c) => c && withMessages(c, [event.message]));
      }
      if (event.type === 'conversation') setConversation((c) => c && { ...c, ...event.conversation });
    };

    connection.current = connectToConversation(id, { from, onEvent });

    return () => {
      active = false;
      connection.current?.close?.();
      connection.current = null;
    };
  }, [id, from]);

  const send = useCallback(async ({ text = '', file = null }) => {
    if (!file && !connection.current) throw new Error('Connecting to the chat. Please try again.');
    const sent = file ? await sendAttachment(id, from, { text, file }) : await connection.current.send(text);
    // The mock returns the whole conversation and announces it with an event of its own.
    if (sent?.sentAt) setConversation((c) => c && withMessages(c, [sent]));
  }, [id, from]);

  return { conversation, setConversation, send };
}
