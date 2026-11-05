// Shared P5 presentation labels and formatting. Computation is unchanged.
export const SLOT_ICON = { TOP: '👚', BOTTOM: '👖', OUTERWEAR: '🧥', DRESS: '👗', SHOES: '👟' };
export const TEMPLATE_LABEL = {
  top_bottom_shoes: 'Top + bottom + shoes', top_bottom_outer_shoes: 'Top + bottom + layer + shoes',
  dress_shoes: 'Dress + shoes', dress_outer_shoes: 'Dress + layer + shoes',
};
const OCCASION_LABEL = { casual: 'Casual', work: 'Work', party: 'Party', sport: 'Sport' };
export const contextLabel = c =>
  `${OCCASION_LABEL[c.occasion] || c.occasion} · ${Math.round(c.temp_c)}°C${c.precip_mm > 0 ? ' · rain' : ''}`;
export const pct = x => Math.round(x * 100);
export const scoreTitle = s =>
  `Outfit recommendation score: ${pct(s.total)}/100\n` +
  `• item compatibility: ${pct(s.compat_mean)}% (weakest pair: ${pct(s.compat_min)}%)\n` +
  `• style match: ${pct(s.personalization)}%\n` +
  `• occasion and weather match: ${pct(s.context)}%`;
