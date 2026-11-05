// Voice for the chat with Cher.
//   transcribeAudio(blob, language?) -> { text, language }   POST /api/chat/voice/transcribe (raw audio body, Groq Whisper)
//   fetchSpeech(text, language?)     -> Blob (audio/mpeg)     POST /api/chat/voice/speak      (Microsoft Edge neural voice)
// language: 'fr' | 'en' | 'ar' (Arabic = Tunisian voice). Omit for auto-detection.
// Errors are shaped like the ones from api() (status + guidance.code), so chatErrorMessage() in chat.js keeps working.
// NOTE: these two calls need a raw body / a binary response, which a JSON helper cannot do, so they use fetch directly with the
// session cookie. If your api() adds extra headers (CSRF token, dev user id), add them in voiceFetch() below.
const PREFIX = '/api/chat/voice';

async function voiceFetch(path, init) {
  let response;
  try {
    response = await fetch(`${PREFIX}${path}`, { credentials: 'same-origin', ...init });
  } catch {
    throw Object.assign(new Error('Some of DressMe’s services are unavailable right now.'), { status: 503, guidance: { code: 'backend_unavailable' } });
  }
  if (response.ok) return response;
  let detail = {};
  try { detail = (await response.json())?.detail || {}; } catch { /* not JSON */ }
  throw Object.assign(new Error(detail.message || `Voice request failed (${response.status})`), { status: response.status, guidance: { code: detail.code || '' } });
}

export async function transcribeAudio(blob, language = '') {
  const query = language ? `?language=${encodeURIComponent(language)}` : '';
  const response = await voiceFetch(`/transcribe${query}`, { method: 'POST', headers: { 'Content-Type': blob.type || 'audio/webm' }, body: blob });
  return response.json();
}

export async function fetchSpeech(text, language = null) {
  const response = await voiceFetch('/speak', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(language ? { text, language } : { text }),
  });
  return response.blob();
}

// Last resort when Cher's neural voice is unreachable: the browser's own voices (quality and Arabic support vary by device).
const BROWSER_LANG = { fr: 'fr-FR', en: 'en-US', ar: 'ar-TN' };
export function browserSpeak(text, language, { onEnd } = {}) {
  if (!('speechSynthesis' in window)) return false;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = BROWSER_LANG[language] || 'en-US';
  utterance.onend = utterance.onerror = () => onEnd?.();
  window.speechSynthesis.speak(utterance);
  return true;
}
export function stopBrowserSpeech() { try { window.speechSynthesis?.cancel(); } catch { /* ignore */ } }

// Tiny silent WAV: playing it inside a click "unlocks" the shared <audio> element so replies can start later (Safari / iOS).
export const SILENT_WAV = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=';

export const MAX_RECORDING_MS = 30000;
