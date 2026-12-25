import { useEffect, useState } from 'react';
import { downloadAttachment } from '../../api/chatApi';

// Pieces shared by the customer chat widget and the support agent screen.

export const formatTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
export const formatSize = (bytes) =>
  (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`);

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Files are private: they are fetched with the login (or guest token), which a plain
 * <img src> or link cannot send. Images and videos load at once, PDFs when clicked.
 */
export function Attachment({ file, conversationId }) {
  const [url, setUrl] = useState(null);
  const [error, setError] = useState('');
  const isImage = file.type.startsWith('image/');
  const isVideo = file.type.startsWith('video/');
  const isRemote = file.id != null;

  useEffect(() => {
    if (!isRemote || !(isImage || isVideo)) return undefined;
    let objectUrl = null;
    let active = true;
    downloadAttachment(conversationId, file.id).then((blob) => {
      if (!active) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
    }, () => {}); // stays a file card, which can be clicked to try again
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [isRemote, isImage, isVideo, conversationId, file.id]);

  const download = async () => {
    setError('');
    try { saveBlob(await downloadAttachment(conversationId, file.id), file.name); }
    catch (err) { setError(err.message); }
  };

  return (
    <AttachmentView file={{ ...file, url: url ?? file.url }} isImage={isImage} isVideo={isVideo}
      onDownload={isRemote ? download : null} error={error} />
  );
}

function AttachmentView({ file, isImage, isVideo, onDownload, error }) {
  if (file.url && isImage) {
    return <a href={file.url} target="_blank" rel="noreferrer"><img className="chat-msg__image" src={file.url} alt={file.name} /></a>;
  }
  if (file.url && isVideo) return <video className="chat-msg__image" src={file.url} controls />;
  const label = isImage ? 'IMG' : isVideo ? 'VID' : 'PDF';
  const body = (
    <>
      <span className="chat-msg__file-icon" aria-hidden="true">{label}</span>
      <span className="chat-msg__file-meta">
        <strong>{file.name}</strong>
        <span>{error || formatSize(file.size)}</span>
      </span>
    </>
  );
  if (onDownload) {
    return <button type="button" className="chat-msg__file" onClick={onDownload} aria-label={`Download ${file.name}`}>{body}</button>;
  }
  return file.url
    ? <a className="chat-msg__file" href={file.url} download={file.name}>{body}</a>
    : <span className="chat-msg__file">{body}</span>;
}

/** One chat line. `mine` puts it on the right in dark. */
export function ChatMessage({ message, mine, conversationId }) {
  if (message.from === 'system') {
    return <p className="chat-system">{message.text}</p>;
  }
  return (
    <div className={`chat-msg chat-msg--${mine ? 'me' : 'agent'}`}>
      <div className="chat-msg__bubble">
        {message.attachment && <Attachment file={message.attachment} conversationId={conversationId} />}
        {message.text && <p>{message.text}</p>}
      </div>
      <time className="chat-msg__time" dateTime={message.sentAt}>{formatTime(message.sentAt)}</time>
    </div>
  );
}

export function PaperclipIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.6-8.6a3.7 3.7 0 0 1 5.2 5.2l-8.6 8.6a1.8 1.8 0 0 1-2.6-2.6l7.9-7.9" />
    </svg>
  );
}

export function SendIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}

export function CloseIcon({ size = 22 }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}
