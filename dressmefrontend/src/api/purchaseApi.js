// Client Should I Buy (P6). Même contrat JSON que le notebook ; l'identité vient du cookie de session.
const BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

async function post(path, body) {
  const r = await fetch(`${BASE}/api/purchase${path}`, {
    method: 'POST',
    credentials: 'include',                       // cookie dressme_session ; NE PAS envoyer de user_id
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => null);
  if (!r.ok) {
    const e = data?.error ?? {};
    const err = new Error(e.message || `Purchase API error ${r.status}`);
    err.code = e.code; err.status = r.status; err.requestId = e.request_id;
    throw err;                                    // codes : unknown_product, price_required, bad_image,
  }                                               // unsupported_category, backend_unavailable (503), ...
  return data;
}

export const shouldIBuyProduct = (productId, priceTnd) =>
  post('/should-i-buy', { product_id: productId, ...(priceTnd ? { price_tnd: priceTnd } : {}) });

export async function shouldIBuyPhoto(file, priceTnd) {
  const b64 = await new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(String(fr.result).split(',')[1]);
    fr.onerror = () => rej(new Error('Read failed'));
    fr.readAsDataURL(file);
  });
  return post('/should-i-buy', { image_b64: b64, price_tnd: priceTnd });
}

export const rankProducts = (productIds = null, topK = 10) =>
  post('/rank', { product_ids: productIds, top_k: topK });

// Réponse : { request_id, path, decision:{ verdict, score, reasons[], compatible_outfits[], features,
//   rules_triggered[], degraded_signals[] }, candidate, latency_ms }
// Si decision.degraded_signals contient "style" : proposer le quiz (StyleQuizPage) à l'utilisateur.
