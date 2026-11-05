import { api } from './api';

export const tryonHealth = () => api('/p1/tryon/health');
export const tryonConnection = () => api('/p1/tryon/connection-test');
export function createSession(file, originalIsDress = false) {
  const form = new FormData(); form.append('file', file); form.append('original_is_dress', String(originalIsDress));
  return api('/p1/tryon/sessions', { method: 'POST', form });
}
// Create a fresh private VTO session with the latest still-valid personal photo
// of the SAME authenticated account. Never exposes the photo or user_id to JS.
export const createSessionFromLatestPhoto = () =>
  api('/p1/tryon/sessions/from-latest-photo', { method: 'POST' });
export const loadSession = id => api(`/p1/tryon/sessions/${id}`);
export const sessionImagePath = id => `/p1/tryon/sessions/${id}/image`;
export function renderOutfit(id, slots) {
  return api(`/p1/tryon/sessions/${id}/core`, { method: 'POST', json: {
    upper_item_id: slots.upper || null, lower_item_id: slots.lower || null,
    onepiece_item_id: slots.onepiece || null, seed: 42, long_edge: 640,
  } });
}
export function renderAccessory(id, itemId, kind) {
  return api(`/p1/tryon/sessions/${id}/accessories`, { method: 'POST',
    json: { item_id: itemId, kind, seed: 42, long_edge: 640 } });
}
export const undoTryon = id => api(`/p1/tryon/sessions/${id}/undo`, { method: 'POST' });
export const resetTryon = id => api(`/p1/tryon/sessions/${id}/reset`, { method: 'POST' });
export const deleteTryon = id => api(`/p1/tryon/sessions/${id}`, { method: 'DELETE' });
