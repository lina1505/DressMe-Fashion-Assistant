// Should I Buy (P6) — uses the shared api() helper: same-origin, session cookie, ApiError.
// Errors: ApiError.message is human readable, ApiError.guidance.code is one of
// unknown_product | price_required | bad_image | image_too_large | unsupported_category |
// bad_request | backend_unavailable (HTTP 503) and, for links: bad_link | link_unreachable | no_product_found |
// link_image_unusable | rate_limited (HTTP 429). For a link without a price (price_required) the error also carries
// `extracted` ({title, brand, host, price, currency}) so the page can say what was found.
import { api } from './api';

const PREFIX = '/api/purchase';

export const shouldIBuyProduct = (productId, priceTnd) =>
  api(`${PREFIX}/should-i-buy`, {
    method: 'POST',
    json: { product_id: productId, ...(priceTnd ? { price_tnd: Number(priceTnd) } : {}) },
  });

const toBase64 = file => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(',')[1]);
  reader.onerror = () => reject(new Error('Could not read the photo.'));
  reader.readAsDataURL(file);
});

export async function shouldIBuyPhoto(file, priceTnd) {
  return api(`${PREFIX}/should-i-buy`, {
    method: 'POST',
    json: { image_b64: await toBase64(file), price_tnd: Number(priceTnd) },
  });
}

// A product page link (any web shop). The server fetches the page, reads title/price/picture and runs the same
// analysis as for a photo. `priceTnd` is optional: it overrides the price found on the page, or fills it in when
// the page has none (or shows another currency).
export const shouldIBuyLink = (url, priceTnd) =>
  api(`${PREFIX}/should-i-buy`, {
    method: 'POST',
    json: { url: url.trim(), ...(priceTnd ? { price_tnd: Number(priceTnd) } : {}) },
  });

export const rankProducts = (productIds = null, topK = 10) =>
  api(`${PREFIX}/rank`, { method: 'POST', json: { product_ids: productIds, top_k: topK } });
