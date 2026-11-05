import { api } from './api';

export async function fetchWardrobe() {
  const all = [];
  for (let offset = 0; offset < 1000; offset += 100) {
    const page = await api(`/p1/items?limit=100&offset=${offset}`);
    all.push(...page);
    if (page.length < 100) break;
  }
  return all;
}
export function analyzeCrop(file, choice) {
  // Three UI choices; existing model pipeline intentionally has only two routes.
  const uploadKind = choice === 'shoes' ? 'accessory' : choice;
  const form = new FormData(); form.append('file', file);
  return api(`/p1/closet/preview?upload_kind=${encodeURIComponent(uploadKind)}&upload_intent=${encodeURIComponent(choice)}`, { method: 'POST', form });
}
export function discardDraft(id) {
  return api(`/p1/drafts/${id}`, { method: 'DELETE' });
}
export function confirmDraft(id, { categoryChoice = null, useOriginal = false } = {}) {
  return api(`/p1/drafts/${id}/confirm`, { method: 'POST', json: {
    attributes: {}, category_choice: categoryChoice, use_original: useOriginal
  }});
}
export function changeWardrobeCategory(id, categoryChoice) {
  return api(`/p1/items/${id}/category-choice`, { method: 'PATCH', json: { category_choice: categoryChoice } });
}
export function useOriginalWardrobeImage(id) {
  return api(`/p1/items/${id}/use-original`, { method: 'POST' });
}
export function closeCategoryChoices(record) {
  const meta = record?.prediction_metadata?.category;
  const note = meta?.note || '';
  if (!note.includes('Model candidates:')) return [];
  const part = note.split('Model candidates: ')[1]?.split(';')[0] || '';
  const values = [...part.matchAll(/([^,();]+?)\s*\((0(?:\.\d+)?|1(?:\.0+)?)\)/g)].map(m => ({
    label: m[1].trim(), category: m[1].trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, ''), score: Number(m[2])
  })).filter((v,i,a) => !['unknown','none','accessory','accessories','jewelry','jewellery','other','headwear','footwear','apparel','unclassified'].includes(v.category) && a.findIndex(x=>x.category===v.category)===i).sort((a,b)=>b.score-a.score).slice(0,3);
  if (values.length < 2 || values[0].score > .55 || values[0].score-values[1].score > .04) return [];
  if (values.length >= 3 && values[0].score-values[2].score <= .07) return values;
  return values[0].score-values[1].score <= .025 ? values.slice(0,2) : [];
}
export function deleteWardrobeItem(id) {
  return api(`/p1/items/${id}`, { method: 'DELETE' });
}
export const itemDisplayPath = id => `/p1/items/${id}/display-image`;
export const itemOriginalPath = id => `/p1/items/${id}/image`;
export const draftDisplayPath = id => `/p1/closet/drafts/${id}/display-image`;

export const TOP_CATS = new Set(['top','shirt','tshirt','t_shirt','blouse','sweatshirt','hoodie','sweater','cardigan','jacket','coat','blazer','vest','tank_top','polo','shirt_blouse','top_t_shirt_sweatshirt']);
export const BOTTOM_CATS = new Set(['bottom','pants','trousers','trouser','jeans','shorts','skirt','leggings','joggers','cargo_pants','culottes']);
export const ONEPIECE_CATS = new Set(['dress','jumpsuit','romper','overalls','onepiece']);
const clean = v => (v || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
export function itemSlot(item) {
  if (!item) return null;
  const c = clean(item.category);
  if (item.family === 'footwear') return 'shoes';
  if (item.family === 'bag') return 'bag';
  if (item.family === 'watch') return 'watch';
  if (item.family === 'jewelry') {
    for (const kind of ['necklace','earrings','bracelet','ring']) {
      if (({ necklace:['necklace','necklaces','pendant','pendants','chain','chains'], earrings:['earrings','earring'], bracelet:['bracelet','bracelets','bangle','bangles'], ring:['ring','rings'] })[kind].includes(c)) return kind;
    }
    return null;
  }
  if (item.family === 'garment') {
    if (ONEPIECE_CATS.has(c)) return 'onepiece';
    if (BOTTOM_CATS.has(c)) return 'lower';
    if (TOP_CATS.has(c)) return 'upper';
    return null;
  }
  if (item.family === 'accessory') {
    const aliases = {
      hat:['hat','hats','cap','caps','beanie','beanies','headwear','sun_hat','fedora','beret','bucket_hat'], glasses:['glasses','sunglasses','eyeglasses','spectacles'],
      scarf:['scarf','scarves','muffler'], belt:['belt','belts'], bag:['bag','handbag','handbags','tote_bag','backpack','rucksack','clutch','clutches','wallet'],
      watch:['watch','watches','wrist_watch']
    };
    return Object.keys(aliases).find(kind => aliases[kind].includes(c)) || null;
  }
  return null;
}
export function displayCategory(item) {
  const s = itemSlot(item);
  if (s === 'upper') return 'Tops';
  if (s === 'lower') return 'Bottoms';
  if (s === 'onepiece') return 'Dresses';
  if (s === 'shoes') return 'Shoes';
  if (s === 'bag') return 'Bags';
  if (['hat','scarf','belt','glasses','ring','watch','necklace','earrings','bracelet'].includes(s)) return 'Accessories';
  return 'Other';
}
export const pretty = text => (text || 'Fashion piece').replace(/[_-]/g,' ').replace(/\b\w/g,c => c.toUpperCase());
