// Libellés et formats P5 partagés (fichier sans composant).
export const SLOT_ICON = { TOP: '👚', BOTTOM: '👖', OUTERWEAR: '🧥', DRESS: '👗', SHOES: '👟' };
export const TEMPLATE_LABEL = {
  top_bottom_shoes: 'Top + bottom + shoes', top_bottom_outer_shoes: 'Top + bottom + layer + shoes',
  dress_shoes: 'Dress + shoes', dress_outer_shoes: 'Dress + layer + shoes',
};
const OCCASION_LABEL = { casual: 'Casual', work: 'Work', party: 'Party', sport: 'Sport' };

export const contextLabel = c =>
  `${OCCASION_LABEL[c.occasion] || c.occasion} · ${Math.round(c.temp_c)}°C${c.precip_mm > 0 ? ' · pluie' : ''}`;

export const pct = x => Number.isFinite(Number(x)) ? Math.round(Number(x) * 100) : 0;

// Détail du score au survol : ce que M4 a réellement additionné.
export const scoreTitle = s =>
  `Note de recommandation (classement M4) : ${pct(s.total)}/100\n` +
  `• compatibilité entre les pièces : ${pct(s.compat_mean)} % (paire la plus faible : ${pct(s.compat_min)} %)\n` +
  `• proche de ton style : ${pct(s.personalization)} %\n` +
  `• adapté au contexte : ${pct(s.context)} %`;
