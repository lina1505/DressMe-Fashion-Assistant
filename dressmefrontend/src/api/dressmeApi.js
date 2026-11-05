// DressMe M4/M6A: same session cookie as My Closet and P2.
// When not installed, return a visible error rather than fake outfits/products.
import { api, imageObjectUrl } from '../services/api';

function norm(e) {
  if (!e.code) e.code = e.guidance?.code || (e.status === 404 ? 'MODULE_NOT_INSTALLED' : `HTTP_${e.status ?? 0}`);
  return e;
}
const get = path => api(path).catch(e => { throw norm(e); });
const post = (path, json) => api(path, { method: 'POST', json }).catch(e => { throw norm(e); });

export const recommendOutfits = json => post('/m4/outfits/recommend', json);
export const wardrobeReport = () => get('/m4/wardrobe/report');
export const outfitGain = json => post('/m4/outfit-gain', json);
export const searchProducts = json => post('/m6a/candidates', json);
export const catalogStatus = () => get('/m6a/catalog/status');
export const itemImageUrl = id => imageObjectUrl(`/p1/items/${encodeURIComponent(id)}/display-image`);
