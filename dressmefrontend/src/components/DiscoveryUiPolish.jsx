/**
 * DressMe — English-only display adapter for the existing discovery modals.
 *
 * Intentionally PRESENTATION ONLY: does not modify the source components,
 * response objects, React state, wardrobe images, prices, product URLs,
 * API parameters, scoring or click handlers.
 *
 * Keep OutfitGenerator.jsx and WardrobeGaps.jsx as they are. In particular,
 * do not replace a newer My Mirror integration with an older source file.
 */
import { useEffect } from 'react';

const ENGLISH_TEXT = new Map(Object.entries({
  // Generate Outfit
  'Tenue pour une occasion / météo spécifique': 'Outfits for a specific occasion and weather',
  'Moyenne des probabilités de compatibilité de chaque paire de pièces (M3)': 'Average compatibility between the pieces in this outfit',
  'Proximité avec le style de ta garde-robe': 'How closely this outfit matches your personal style',
  "Adaptation à l'occasion et à la météo": 'How well the outfit fits the occasion and weather',
  'La paire la moins compatible de la tenue (score M3 sous 30 %)': 'A pairing in this outfit has a lower compatibility score',
  "Toutes les paires de pièces ont un score M3 d'au moins 30 %": 'All the item pairings meet the compatibility threshold',
  'Probabilité calibrée que la tenue entière soit cohérente (modèle Siamese de M3, calibré sur Polyvore)': 'Overall outfit compatibility',
  'Résultats de la recommandation': 'Your outfit recommendations',
  'Aucune recommandation disponible.': 'No recommendations available right now.',
  'Aucune recommandation disponible': 'No recommendations available right now',
  'Une erreur est survenue.': 'Something went wrong. Please try again.',
  'Une erreur est survenue': 'Something went wrong. Please try again',
  'Nouvelle pièce': 'New piece',
  'Nouveau': 'New',
  'Dernier ajout': 'Latest addition',
  'Occasion / météo spécifique': 'Specific occasion and weather',
  'Température (°C)': 'Temperature (°C)',
  'Température (°C) — saisie manuelle': 'Temperature (°C)',
  'Température (°C) - saisie manuelle': 'Temperature (°C)',
  'Tenues': 'Outfits',
  'Avec cette pièce': 'Build around this piece',
  'Toutes mes pièces': 'All my closet pieces',
  'Pluie': 'Rain',
  'Accessoires': 'Accessories',
  'Je compose…': 'Putting your outfits together…',
  'Je compose...': 'Putting your outfits together…',
  'Recherche…': 'Searching…',
  'Recherche...': 'Searching…',
  'Voir des produits': 'View shop suggestions',
  'Ouvrir la boutique ↗': 'Explore the shop ↗',
  'Ouvrir la boutique': 'Explore the shop',
  'Retirer': 'Remove',
  'Générer': 'Generate',
  'Générer des tenues': 'Generate outfits',
  'Pièces': 'Pieces',
  'Pièce': 'Piece',
  'Détails de la tenue': 'Outfit details',
  'Paires': 'Item matches',
  'paires': 'Item matches',
  'ton style': 'Your style',
  'contexte': 'Occasion & weather',
  'aucun point faible marqué': 'No major pairing issues',
  'pièces partagées': 'Some pieces reused',
  'Aucun produit disponible pour ce slot.': 'No suitable shop finds right now.',
  'Aucun produit disponible': 'No suitable shop finds right now.',
  'IL TE MANQUE': 'COMPLETE YOUR LOOK',
  'Avertissements et garde-robe': 'Closet details',
  'Haut': 'Top',
  'Bas': 'Bottom',
  'Veste': 'Outerwear',
  'Robe': 'Dress',
  'Chaussures': 'Shoes',
  'Sac': 'Bag',
  'Sacs': 'Bags',
  'Lunettes': 'Glasses',
  'Bijoux': 'Jewelry',
  'Saison': 'Season',
  'Couleurs': 'Colors',
  'Ton style': 'Your style',
  'Bonne association': 'Good match',
  'Association incertaine': 'Possible match',
  'Association inhabituelle': 'Unusual combination',
  'Pourquoi cette tenue ?': 'Why this look?',
  'Pourquoi cette tenue ? ✦': 'Why this look? ✦',
  'Analyse de la tenue…': 'Checking your outfit…',
  'Analyse de la tenue...': 'Checking your outfit…',
  'M3 · COMPATIBILITÉ & EXPLICATION': 'WHY THIS LOOK WORKS',
  'M3 · COMPATIBILITE & EXPLICATION': 'WHY THIS LOOK WORKS',
  'Fermer': 'Close',
  'Langue': 'Language',
  'Aucune tenue compatible trouvée.': 'No suitable outfits found. Try another occasion or piece.',
  'Aucune tenue trouvée.': 'No outfits found. Try different options.',
  'Aucune combinaison trouvée.': 'No outfit combinations found. Try changing your filters.',
  'Aucun résultat': 'No results found',
  'Aucune suggestion disponible': 'No suggestions available',
  'Le rendu est préparé avant d’ouvrir My Mirror avec ta dernière photo disponible. Si tu n’as jamais fourni de photo, My Mirror te la demandera une fois puis générera le look. Sauvegarde ensuite le résultat dans My Looks.':
    'Your look will open in My Mirror with your latest photo. If you have not added one yet, you can upload it there. Save your finished look in My Looks.',
  'Le rendu est préparé avant d\'ouvrir My Mirror avec ta dernière photo disponible. Si tu n\'as jamais fourni de photo, My Mirror te la demandera une fois puis générera le look. Sauvegarde ensuite le résultat dans My Looks.':
    'Your look will open in My Mirror with your latest photo. If you have not added one yet, you can upload it there. Save your finished look in My Looks.',

  // Find Gaps
  'Mode test': 'Advanced options',
  'Test mode': 'Advanced options',
  'Wardrobe coverage': 'Wardrobe coverage',
  'Catégories absentes selon les attributs P1 du Closet. Information seulement : ce ne sont pas des achats obligatoires, ni des gaps de compatibilité.':
    'Explore which clothing categories are represented in your closet. This is not a shopping list.',
  'Aucune absence prioritaire repérée parmi les catégories examinées.':
    'Your closet covers the main categories we checked.',
  'pièces analysées': 'pieces analyzed',
  'avec partenaires': 'pieces with matches',
  'Budget maximal par produit (TND, facultatif)': 'Maximum price per item (TND)',
  'Budget maximal par produit': 'Maximum price per item',
  'Sans limite': 'No limit',
  'Produits compatibles proposés': 'Suggested shop finds',
  'Aucun partenaire compatible détecté': 'No compatible closet items found',
  'Aucun partenaire compatible détecté.': 'No compatible closet items found.',
  'Repère les pièces qui manquent de combinaisons. Les suggestions de boutique ne sont jamais ajoutées automatiquement à ton Closet.':
    'Discover pieces that are hard to style with the rest of your closet. Shop suggestions are never added to your closet automatically.',
  'Aucun gap détecté.': 'No wardrobe gaps found.',
  'Aucun gap détecté': 'No wardrobe gaps found',
  'Aucun produit compatible trouvé.': 'No matching products found.',
  'Aucun produit compatible trouvé': 'No matching products found',
  'Produit compatible': 'Matching product',
  'Produits compatibles': 'Matching products',
  'Voir le produit': 'View item',
  'Voir la boutique': 'Visit shop',
  'Acheter': 'View item',
  'gaps détectés': 'wardrobe gaps found',
  'gaps': 'gaps',
  'détails': 'details',
  'articles analysés': 'items analyzed',
  'pièces avec partenaires': 'pieces with matches',
  'Aucun partenaire compatible détecté (meilleur score : 38%).':
    'No matching closet pieces found (best match: 38%).',
  '3 produit(s) compatible(s) proposés': '3 matching shop finds',
}));

// Text may be returned in fragments or contain variable counts / scores.
// These substitutions NEVER change item IDs, data attributes, request values,
// shop URLs or product names.
const REPLACEMENTS = [
  [/Le rendu est préparé avant d[’']ouvrir My Mirror[\s\S]*?Sauvegarde ensuite le résultat dans My Looks\.?/gi,
    'Your look will open in My Mirror with your latest photo. If you have not added one yet, you can upload it there. Save your finished look in My Looks.'],
  [/Repère les pièces qui manquent de combinaisons\.[\s\S]*?ton Closet\.?/gi,
    'Discover pieces that are hard to style with the rest of your closet. Shop suggestions are never added automatically.'],
  [/Catégories absentes selon les attributs P1 du Closet\.[\s\S]*?gaps de compatibilité\.?/gi,
    'See which clothing categories you already own. This overview does not mean you need to buy anything.'],
  [/Aucune absence prioritaire repérée parmi les catégories examinées\.?/gi,
    'Your closet covers the main categories we checked.'],
  [/Aucun partenaire compatible détecté\s*\(\s*meilleur score\s*:\s*(\d+(?:[.,]\d+)?\s*%)\s*\)\.?/gi,
    'No matching closet pieces found (best match: $1).'],
  [/Aucun partenaire compatible détecté\.?/gi, 'No matching closet pieces found.'],
  [/(\d+)\s*produit\(s\)\s*compatible\(s\)\s*proposés?/gi, '$1 matching shop finds'],
  [/(\d+)\s*produits?\s*compatibles?\s*proposés?/gi, '$1 matching shop finds'],
  [/(\d+)\s*produits?\s*compatibles?\s*détectés?/gi, '$1 matching products found'],
  [/\bproduit\(s\)\s*compatible\(s\)\b/gi, 'matching products'],
  [/\bmeilleur score\s*:/gi, 'best match:'],
  [/\bpièces analysées\b/gi, 'pieces analyzed'],
  [/\barticles analysés\b/gi, 'items analyzed'],
  [/\bavec partenaires\b/gi, 'with matches'],
  [/\bBudget maximal par produit\s*\(TND,\s*facultatif\)/gi, 'Maximum price per item (TND)'],
  [/\bBudget maximal par produit\b/gi, 'Maximum price per item'],
  [/\bSans limite\b/gi, 'No limit'],
  [/\bTempérature\b/gi, 'Temperature'],
  [/\bTenues\b/gi, 'Outfits'],
  [/\bAvec cette pièce\b/gi, 'Build around this piece'],
  [/\bToutes mes pièces\b/gi, 'All my closet pieces'],
  [/\bPluie\b/gi, 'Rain'],
  [/\bAccessoires\b/gi, 'Accessories'],
  [/\bVoir des produits\b/gi, 'View shop suggestions'],
  [/\bOuvrir la boutique\b/gi, 'Explore the shop'],
  [/\bPourquoi cette tenue\s*\?/gi, 'Why this look?'],
  [/\bAvertissements et garde-robe\b/gi, 'Closet details'],
  [/\bpoint faible\s*:/gi, 'Needs attention:'],
  [/\baucun point faible marqué\b/gi, 'No major pairing issues'],
  [/\bpièces partagées\b/gi, 'Some pieces reused'],
  [/\bpaires\s+(\d+(?:[.,]\d+)?%)/gi, 'Item compatibility $1'],
  [/\bton style\s+(\d+(?:[.,]\d+)?%)/gi, 'Your style $1'],
  [/\bcontexte\s+(\d+(?:[.,]\d+)?%)/gi, 'Occasion & weather $1'],
  [/\btype deviné\b/gi, 'Category estimated'],
  [/\bà vérifier\b/gi, 'Please check'],
  [/\bderni[èe]re? ajout\b/gi, 'newest'],
  [/\bRecherche\s*…/gi, 'Searching…'],
  [/\bJe compose\s*…/gi, 'Styling your outfits…'],
  [/\bcomptes? des pièces\b/gi, 'closet pieces'],
  [/\bTop \+ bottom \+ shoes\b/gi, 'Top + bottom + shoes'],
  [/\bModèle\b/gi, 'AI match'],
  [/\b(compatibilité|compatibilit[eé]) de la tenue\s*\(M3\)/gi, 'outfit compatibility'],
  [/\bMoyenne des probabilités de compatibilité de chaque paire de pièces\s*\(M3\)/gi, 'Average outfit item compatibility'],
  [/\bProximité avec le style de ta garde-robe\b/gi, 'How closely the outfit matches your style'],
  [/\bAdaptation à l'occasion et à la météo\b/gi, 'How well the outfit fits the occasion and weather'],
  [/\b(?:Une erreur est survenue|Une erreur s'est produite)\b/gi, 'Something went wrong'],
  [/\bAucun résultat trouvé\b/gi, 'No results found'],
  [/\bNouveau\b/gi, 'New'],
  [/\bAucune recommandation disponible\b/gi, 'No recommendations available right now'],
  [/\bM3\s*·\s*COMPATIBILITÉ\s*&\s*EXPLICATION\b/gi, 'WHY THIS LOOK WORKS'],
];

const DEVELOPER_TERMS = /\b(?:Siamese|FashionSigLIP|Eya\s*P2|Eya|P1|M3|M4|M5|P5|pipeline)\b/i;
const TECHNICAL_GAP_DIAGNOSTIC = [
  /\bdiagnostic\s*:\s*compatibilit[eé]\s+siamese\s*m3\b/i,
  /\brecommandations\s*:\s*m3\s*\+\s*style\s+eya\s+p2\b/i,
  /\ble style de ton profil est pris en compte\.[\s\S]*?boutiques externes\b/i,
];

// These are NOT UI labels; preserve authentic clothing and shop data as sent.
const DATA_TEXT = [
  '.m3-gap-product strong', '.m3-gap-product small',
  '.p5-product-body strong', '.p5-product-body small',
  '.p5-piece small', '.p5-piece-colour',
  '.m3-cl-thumb figcaption', '.p5-required .p5-piece',
  'input', 'textarea', 'code',
].join(',');

function looksLikeInternalGapDiagnostic(value) {
  return TECHNICAL_GAP_DIAGNOSTIC.some(re => re.test(value || ''));
}

function replaceText(raw, parent) {
  const trimmed = raw.trim();
  if (!trimmed) return raw;
  if (looksLikeInternalGapDiagnostic(trimmed)) return '';

  const direct = ENGLISH_TEXT.get(trimmed);
  if (direct) return raw.replace(trimmed, direct);

  let translated = raw;
  for (const [pattern, replacement] of REPLACEMENTS) {
    translated = translated.replace(pattern, replacement);
  }

  // Friendly explanation notes instead of implementation details.
  if (parent?.closest('.m3-panel .m3-foot') && DEVELOPER_TERMS.test(translated)) {
    return 'These recommendations combine outfit compatibility, personal style, and practical styling guidance.';
  }
  // Never surface a configuration variable name to the user.
  if (/VITE_DEV_USER_ID\b/i.test(translated)) {
    return 'Outfit recommendations are temporarily unavailable. Please sign in and try again.';
  }
  return translated.replace(/[ \t]{2,}/g, ' ');
}

function hideInternalNotes(modal, mode) {
  if (mode !== 'gaps') return;
  // Delete it from the visible interface, not from the API response.
  // Hiding rather than removeChild is safe when React later re-renders.
  for (const el of modal.querySelectorAll('p, small, li, .p5-diagnosis, [class*="diagnostic"], [class*="diagnosis"]')) {
    if (looksLikeInternalGapDiagnostic(el.textContent)) {
      el.classList.add('dm-discovery-hide-internal');
      el.setAttribute('aria-hidden', 'true');
    }
  }
}

function polish(modal, mode) {
  if (!modal) return;
  hideInternalNotes(modal, mode);

  // Request official English explanations from the existing service, without
  // adding a second explanation endpoint or changing the API contract.
  for (const panel of modal.querySelectorAll('.m3-panel')) {
    if (panel.dataset.dmEnglishRequested) continue;
    const en = [...panel.querySelectorAll('.m3-lang button')]
      .find(button => button.textContent.trim().toUpperCase() === 'EN');
    if (en && !en.classList.contains('on')) {
      panel.dataset.dmEnglishRequested = 'true';
      en.click();
    }
  }

  const walker = document.createTreeWalker(modal, NodeFilter.SHOW_TEXT);
  const changes = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const parent = node.parentElement;
    if (!parent || parent.closest(DATA_TEXT) || parent.closest('.dm-discovery-hide-internal')) continue;
    if (parent.closest('script,style,svg')) continue;
    const next = replaceText(node.nodeValue || '', parent);
    if (next !== node.nodeValue) changes.push([node, next]);
  }
  changes.forEach(([node, text]) => { node.nodeValue = text; });

  // Tooltips and accessibility labels should also be English.
  for (const el of modal.querySelectorAll('[title], [aria-label], [placeholder]')) {
    if (el.closest(DATA_TEXT)) continue;
    if (el.matches('.m3-fact[title]')) {
      el.setAttribute('title', 'How this factor contributes to the outfit recommendation');
    }
    for (const attr of ['title', 'aria-label', 'placeholder']) {
      if (!el.hasAttribute(attr)) continue;
      const value = el.getAttribute(attr);
      const next = replaceText(value, el);
      if (next !== value) el.setAttribute(attr, next);
    }
  }
}

export default function DiscoveryUiPolish({ mode }) {
  useEffect(() => {
    const root = document.querySelector(`.dm-discovery-host-${mode}`);
    if (!root) return undefined;
    let frame = 0;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        polish(root.querySelector('.p5-modal'), mode);
      });
    };
    schedule();
    const observer = new MutationObserver(schedule);
    observer.observe(root, { subtree: true, childList: true, characterData: true });
    return () => { observer.disconnect(); if (frame) cancelAnimationFrame(frame); };
  }, [mode]);
  return null;
}
