import { api } from './api';

export const saveLook = (sessionId, name, source = 'vto') =>
  api('/p1/outfits', { method: 'POST', json: { session_id: sessionId, name: name.trim() || 'My Look', source } });
export const listLooks = ({ limit = 40, offset = 0, favoriteOnly = false } = {}) =>
  api(`/p1/outfits?limit=${limit}&offset=${offset}&favorite_only=${favoriteOnly}`);
export const readLook = id => api(`/p1/outfits/${id}`);
export const lookImagePath = id => `/p1/outfits/${id}/image`;
export const setLookFavorite = (id, value) =>
  api(`/p1/outfits/${id}/favorite`, { method: 'PATCH', json: { is_favorite: value } });
export const recordLookWear = id => api(`/p1/outfits/${id}/wears`, { method: 'POST' });
export const listLookWears = id => api(`/p1/outfits/${id}/wears`);
export const undoLookWear = (id, wearId) => api(`/p1/outfits/${id}/wears/${wearId}`, { method: 'DELETE' });
export const deleteLook = id => api(`/p1/outfits/${id}`, { method: 'DELETE' });
