import { forwardRef, useRef, useState } from 'react';
import { validateAttachment, readAttachment, MAX_ATTACHMENT_MB } from '../../api/chatApi';
import { CloseIcon, PaperclipIcon, SendIcon, formatSize } from './ChatMessage';

/**
 * Message box with an attachment button (PDF, image, video). Used by the customer widget
 * and the support agent screen. onSend({ text, attachment }) may return a promise.
 */
const ChatComposer = forwardRef(function ChatComposer({ onSend, disabled = false, placeholder = 'Write a message…' }, inputRef) {
  const [draft, setDraft] = useState('');
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [sending, setSending] = useState(false);
  const fileRef = useRef(null);

  const canSend = !disabled && !sending && (draft.trim() || file);

  const submit = async (e) => {
    e?.preventDefault();
    if (!canSend) return;
    setSending(true);
    setError('');
    try {
      const attachment = file ? await readAttachment(file) : null;
      await onSend({ text: draft.trim(), attachment });
      setDraft('');
      setFile(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  };

  const pickFile = (e) => {
    const picked = e.target.files?.[0];
    e.target.value = '';
    if (!picked) return;
    const problem = validateAttachment(picked);
    setError(problem ?? '');
    setFile(problem ? null : picked);
  };

  return (
    <form className="chat-composer" onSubmit={submit}>
      {error && <p className="chat-composer__error" role="alert">{error}</p>}
      {file && (
        <div className="chat-pending">
          <span className="chat-pending__name">{file.name}</span>
          <span className="chat-pending__size">{formatSize(file.size)}</span>
          <button type="button" className="chat-pending__remove" onClick={() => setFile(null)} aria-label="Remove attachment">
            <CloseIcon size={14} />
          </button>
        </div>
      )}
      <div className="chat-compose">
        <button
          type="button"
          className="chat-compose__attach"
          onClick={() => fileRef.current?.click()}
          disabled={disabled}
          aria-label="Attach a file"
          title={`PDF, image or video, up to ${MAX_ATTACHMENT_MB} MB`}
        >
          <PaperclipIcon />
        </button>
        <input ref={fileRef} type="file" accept="application/pdf,image/*,video/*" hidden onChange={pickFile} data-testid="chat-file" />
        <textarea
          ref={inputRef}
          className="chat-compose__input"
          rows={1}
          placeholder={placeholder}
          value={draft}
          disabled={disabled}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) submit(e); }}
          aria-label="Message"
        />
        <button type="submit" className="chat-compose__send" disabled={!canSend} aria-label="Send message">
          <SendIcon />
        </button>
      </div>
    </form>
  );
});

export default ChatComposer;
