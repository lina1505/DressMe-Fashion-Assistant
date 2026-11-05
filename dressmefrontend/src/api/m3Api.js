// DressMe M3/M5: use the app's authenticated same-origin API, never a dev user header.
import { api } from '../services/api';

function normalizeError(e) {
  if (!e.code) e.code = e.guidance?.code || (e.status === 404 ? 'NOT_AVAILABLE' : `HTTP_${e.status ?? 0}`);
  return e;
}
const get = path => api(path).catch(e => { throw normalizeError(e); });
const post = (path, json) => api(path, { method: 'POST', json }).catch(e => { throw normalizeError(e); });

export const m3Health = () => get('/m3/health');
export const explainOutfit = json => post('/m3/explain', json);
export const outfitCompatibility = json => post('/m3/compatibility/outfit', json);
export const itemSimilarity = json => post('/m3/similarity', json);
export const itemRedundancy = json => post('/m3/redundancy', json);
export const wardrobeCleanup = json => post('/m3/wardrobe/cleanup', json);

// M5 will be available only once its backend is installed; no mock fallback.
export const wardrobeGaps = ({ budget, minPartners } = {}) => {
  const q = new URLSearchParams();
  if (budget !== null && budget !== undefined && budget !== '') q.set('budget_tnd', String(budget));
  if (minPartners && minPartners > 1) q.set('min_partners', String(minPartners));
  return get(`/gaps${q.size ? `?${q}` : ''}`);
};

// XAI similarite : appel authentifie par la session DressMe existante.
export const explainSimilarity = json => post('/m3/similarity/explain', json);
export const validateSimilarity = json => post('/m3/similarity/explain/validate', json);
