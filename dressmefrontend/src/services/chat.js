// Chat with Cher — uses the shared api() helper (same-origin, session cookie, ApiError), like services/purchase.js.
// POST /api/chat/message -> { session_id, answer, route, cards[], suggestions[], assumptions[] }
//   card types: outfit | product | verdict | gaps | bundle   (built by the backend from real tool results)
// Errors: ApiError.message is readable; ApiError.guidance.code is one of
//   rate_limited (429) | busy (429) | image_too_large (413) | bad_request (422) | backend_unavailable.
// The conversation (id + messages) is kept in sessionStorage so a page reload continues it; "New chat" clears it.
import { api } from './api';

const PREFIX = '/api/chat';
const KEY = 'dressme.cher.chat.v1';
const MAX_STORED = 40;
export const MAX_IMAGE_BYTES = 8 * 1024 * 1024;

export function loadChat() {
  try {
    const raw = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    if (raw && Array.isArray(raw.messages)) return raw;
  } catch { /* storage unavailable or corrupted: start fresh */ }
  return { sessionId: null, messages: [] };
}

export function saveChat(sessionId, messages) {
  try { sessionStorage.setItem(KEY, JSON.stringify({ sessionId, messages: messages.slice(-MAX_STORED) })); } catch { /* quota: ignore */ }
}

const toBase64 = file => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(',')[1]);
  reader.onerror = () => reject(new Error('Could not read the photo.'));
  reader.readAsDataURL(file);
});

export async function sendChatMessage({ text, image = null, sessionId = null }) {
  const json = { text: text || '' };
  if (sessionId) json.session_id = sessionId;
  if (image) json.image_b64 = await toBase64(image);
  return api(`${PREFIX}/message`, { method: 'POST', json });
}

export async function resetChat(sessionId) {
  try { sessionStorage.removeItem(KEY); } catch { /* ignore */ }
  if (sessionId) { try { await api(`${PREFIX}/session/${encodeURIComponent(sessionId)}`, { method: 'DELETE' }); } catch { /* best effort */ } }
}

// A friendly Cher-style message for transport / auth / limit errors (provider quota is already a normal answer from the backend).
export function chatErrorMessage(error) {
  const code = error?.guidance?.code;
  if (code === 'rate_limited' || code === 'busy') return error.message || 'Give me a minute, darling — you are chatting very fast.';
  if (code === 'image_too_large') return 'That photo is too big (8 MB max). Could you send a smaller one?';
  if (error?.status === 401 || error?.status === 403) return 'Your session has expired. Please sign in again.';
  if (error?.status === 503 || code === 'backend_unavailable') return 'Some of DressMe’s services are unavailable right now. Please try again in a moment.';
  return error?.message || 'Something went wrong on my side. Please try again.';
}
