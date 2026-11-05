// DressMe M4 -> VTO : independent composition validation and rendering.
// No catalog items or client-supplied user_id; backend verifies every owner too.
import { renderOutfit, renderAccessory } from './tryon';

// A generated outfit contains only user-owned UUID references. Validate them against
// the authenticated /p1/items result before any inference is attempted.
export function planGeneratedTryOn(ownedItems, refs) {
  const EMPTY = { upper: null, lower: null, onepiece: null };
  const byId = new Map(ownedItems.map(item => [String(item.item_id), item]));
  const slots = { ...EMPTY };
  const extras = [];
  const warnings = [];
  const usedKinds = new Set();
  for (const ref of refs || []) {
    const item = byId.get(String(ref?.item_id));
    if (!item) return { error: 'Une pièce de la tenue n’appartient pas à ce compte. Recharge My Closet.' };
    if (!item.slot) return { error: `Type de vêtement non compatible avec My Mirror : ${item.category}.` };
    if (item.slot === 'onepiece') {
      if (slots.upper || slots.lower) return { error: 'Combinaison robe et deux pièces incompatible avec le VTO.' };
      slots.onepiece = item.item_id;
    } else if (item.slot === 'upper' || item.slot === 'lower') {
      if (slots.onepiece) return { error: 'La robe ne peut pas être combinée à des hauts/bas en VTO.' };
      if (slots[item.slot]) {
        warnings.push(`My Mirror ne superpose pas deux pièces ${item.slot} : ${item.category} est ignoré.`);
      } else slots[item.slot] = item.item_id;
    } else if (!usedKinds.has(item.slot)) {
      usedKinds.add(item.slot);
      extras.push({ kind: item.slot, item_id: item.item_id });
    } else warnings.push(`Plusieurs accessoires ${item.slot} : seul le premier sera appliqué.`);
  }
  if (!Object.values(slots).some(Boolean)) return { error: 'Aucune pièce principale compatible avec My Mirror.' };
  return { slots, extras, warnings };
}


export async function renderGeneratedLook(state, plan) {
  const warnings = [...plan.warnings];
  let rendered = await renderOutfit(state.session_id, plan.slots);
  for (const extra of plan.extras) {
    try {
      rendered = await renderAccessory(state.session_id, extra.item_id, extra.kind);
    } catch (err) {
      warnings.push(`L'accessoire ${extra.kind} n'a pas pu être appliqué : ${err.message}`);
      break;
    }
  }
  return { session: rendered, warnings };
}
