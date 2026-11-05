// « Generate outfit » (P5 / M4) : uniquement les pièces de My Closet, diagnostic vers Find My Gaps.
// « Avec cette pièce » : tenues construites autour d'une pièce choisie dans My Closet (required_item_id).
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { recommendOutfits, wardrobeReport } from '../api/dressmeApi';
import { fetchWardrobe, itemSlot, pretty } from '../services/wardrobe';
import { createSessionFromLatestPhoto } from '../services/tryon';
import { planGeneratedTryOn, renderGeneratedLook } from '../services/generatedTryOn';   // lecture seule (P1) : couleur des pièces
import M3Explain from './M3Explain';

// Même seuil que M3 (explain.WEAK_PAIR_MAX) : une paire n'est « point faible » que sous 30 %.
import { Piece, ScoreChip } from './P5Pieces';
import { TEMPLATE_LABEL, pct } from './p5Format';
import './P5.css';

const WEAK_PAIR_MAX = 0.3;
const OCCASIONS = [['casual', 'Casual'], ['work', 'Work'], ['party', 'Party'], ['sport', 'Sport']];
const SLOT_LABEL = { TOP: 'Haut', BOTTOM: 'Bas', OUTERWEAR: 'Veste', DRESS: 'Robe', SHOES: 'Chaussures' };
const SHOP_QUERY = { TOP: 'top', BOTTOM: 'trousers', OUTERWEAR: 'jacket', DRESS: 'dress', SHOES: 'shoes' };
const OUTFIT_SLOTS = ['DRESS', 'TOP', 'BOTTOM', 'OUTERWEAR', 'SHOES'];
const USABLE = new Set(['recognized', 'defaulted', 'low_confidence']);

// Pièces de My Closet utilisables comme pièce imposée : rapport M4 (slot, article, statut) + couleur P1.
// Le rapport est trié du plus récent au plus ancien : la première pièce est le dernier ajout.
async function loadClosetPieces() {
  const [report, rows] = await Promise.all([wardrobeReport(), fetchWardrobe().catch(() => [])]);
  const colour = new Map(rows.map(r => [r.item_id, r.attributes?.primary_color]));
  return (report.wardrobe_report?.items || [])
    .filter(e => USABLE.has(e.status) && OUTFIT_SLOTS.includes(e.slot))
    .map((e, i) => ({ item_id: e.item_id, slot: e.slot, article: e.article, classification: e.status,
                      colour: colour.get(e.item_id) ? pretty(colour.get(e.item_id)) : '', latest: i === 0, flags: [] }));
}

export default function OutfitGenerator({ onClose, onOpenGaps }) {
  const navigate = useNavigate();
  const [missingBackend, setMissingBackend] = useState(false);
  const [useContext, setUseContext] = useState(false);
  const [occasion, setOccasion] = useState('casual');
  const [temp, setTemp] = useState(22);
  const [rain, setRain] = useState(false);
  const [topK, setTopK] = useState(3);
  const [accessories, setAccessories] = useState(true);
  const [loading, setLoading] = useState(false);
  const [visualizingRank, setVisualizingRank] = useState(null);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [pieces, setPieces] = useState([]);
  const [required, setRequired] = useState('');
  const requestVersion = useRef(0);
  const chosen = pieces.find(p => p.item_id === required) || null;

  // Les résultats appartiennent uniquement à la dernière configuration soumise.
  // Un changement d'occasion pendant une requête ne doit pas afficher ses anciens résultats.
  useEffect(() => {
    requestVersion.current += 1;
    setResult(null);
    setError(null);
    setLoading(false);
  }, [useContext, occasion, temp, rain, topK, accessories, required]);

  useEffect(() => {
    let alive = true;
    loadClosetPieces().then(list => alive && setPieces(list)).catch(() => alive && setPieces([]));
    return () => { alive = false; };
  }, []);

  const generate = async event => {
    event?.preventDefault();
    const version = ++requestVersion.current;
    setLoading(true); setError(null); setMissingBackend(false); setResult(null);
    try {
      const response = await recommendOutfits({
        ...(useContext && { context: { occasion, temp_c: Number(temp), precip_mm: rain ? 4 : 0 } }),
        top_k: Number(topK), include_accessories: accessories,
        ...(required && { required_item_id: required }),
      });
      if (version === requestVersion.current) setResult(response);
    } catch (e) {
      if (version === requestVersion.current) {
        setError(e);
        setMissingBackend(e.status === 404 && e.code === 'MODULE_NOT_INSTALLED');
        setResult(null);
      }
    } finally {
      if (version === requestVersion.current) setLoading(false);
    }
  };

  const missingGaps = result?.diagnosis?.gaps || [];
  const openShopsForGap = () => {
    const firstMissing = missingGaps.find(g => SHOP_QUERY[g.slot]);
    // /shop is the existing P5/M6A page, NOT the Find My Gaps diagnosis modal.
    // It runs a generic search; M4 never inserts a product into an outfit.
    const query = firstMissing ? `${useContext ? `${occasion} ` : ''}${SHOP_QUERY[firstMissing.slot]}` : '';
    const params = new URLSearchParams();
    if (firstMissing) params.set('category', firstMissing.slot);
    if (query) params.set('q', query);
    onClose?.();
    navigate(`/shop${params.size ? `?${params.toString()}` : ''}`);
  };
  const profileSource = result?.data_sources?.profile;
  const profileIsMock = profileSource?.kind === 'mock' || (profileSource && profileSource.kind !== 'real');
  const sendToMirror = async outfit => {
    if (visualizingRank != null) return;
    const ids = [...(outfit.items || []), ...(outfit.accessories || [])];
    if (!ids.length || ids.some(it => it.source === 'product' || !it.item_id)) return;
    const state = { fromCloset: true, source: 'dressme', generatedOutfit: {
      items: ids.map(it => ({ item_id: it.item_id, slot: it.slot })),
      template: outfit.template, rank: outfit.rank, occasion: useContext ? occasion : null,
    } };
    setVisualizingRank(outfit.rank); setError(null);
    try {
      const wardrobe = await fetchWardrobe();
      const owned = wardrobe.map(it => ({ ...it, slot: itemSlot(it) }));
      const plan = planGeneratedTryOn(owned, ids);
      if (plan.error) throw new Error(plan.error);
      let photoSession;
      try {
        photoSession = await createSessionFromLatestPhoto();
      } catch (err) {
        if (err.status === 404 && /photo/i.test(err.message || '')) {
          // No photo yet: Mirror asks for one and automatically performs VTO after upload.
          onClose?.(); navigate('/mirror', { state }); return;
        }
        throw err;
      }
      // Complete remote inference before navigating: Mirror opens as a viewer.
      const finished = await renderGeneratedLook(photoSession, plan);
      onClose?.();
      navigate('/mirror', { state: {
        ...state, renderedSessionId: finished.session.session_id,
        renderWarnings: finished.warnings,
      } });
    } catch (err) {
      setError({ message: `Visualisation indisponible : ${err.message}` });
    } finally { setVisualizingRank(null); }
  };


  return (
    <div className="dm-closet-modal-scrim" onMouseDown={e => { if (e.target === e.currentTarget) onClose?.(); }}>
      <section className="dm-closet-modal p5-modal" role="dialog" aria-modal="true" aria-label="Generate outfit">
        <button className="dm-closet-modal-close" onClick={onClose} aria-label="Close">×</button>
        <span className="dm-closet-eyebrow">DRESSME / STYLE FILE</span>
        <h2>Generate <em className="p5-pink">outfit</em></h2>



        <form className="p5-form" onSubmit={generate}>
          <label className="p5-check p5-context-toggle">
            <input type="checkbox" checked={useContext} onChange={e => setUseContext(e.target.checked)} />
            Tenue pour une occasion / météo spécifique
          </label>
          {useContext && <>
            <label>Occasion
              <select value={occasion} onChange={e => setOccasion(e.target.value)}>
                {OCCASIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label>Température (°C) — saisie manuelle
              <input type="number" min="-40" max="55" value={temp} onChange={e => setTemp(e.target.value)} />
            </label>
            <label className="p5-check"><input type="checkbox" checked={rain} onChange={e => setRain(e.target.checked)} /> Pluie</label>
          </>}
          <label>Tenues
            <select value={topK} onChange={e => setTopK(e.target.value)}>{[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(n => <option key={n}>{n}</option>)}</select>
          </label>
          <label>Avec cette pièce
            <select value={required} onChange={e => setRequired(e.target.value)} title="Tenues construites autour d'une pièce de My Closet">
              <option value="">Toutes mes pièces</option>
              {OUTFIT_SLOTS.map(slot => {
                const group = pieces.filter(p => p.slot === slot);
                return group.length > 0 && (
                  <optgroup key={slot} label={SLOT_LABEL[slot]}>
                    {group.map(p => <option key={p.item_id} value={p.item_id}>
                      {p.article}{p.colour ? ` · ${p.colour}` : ''}{p.latest ? ' (dernier ajout)' : ''}
                    </option>)}
                  </optgroup>);
              })}
            </select>
          </label>
          <label className="p5-check"><input type="checkbox" checked={accessories} onChange={e => setAccessories(e.target.checked)} /> Accessoires</label>
          <button className="p5-btn" type="submit" disabled={loading}>{loading ? 'Je compose…' : 'Generate ✦'}</button>
        </form>

        {chosen && (
          <div className="p5-required">
            <Piece it={chosen} />
            <p className="p5-muted">Tenues construites autour de cette pièce. <button type="button" className="p5-link p5-link-btn" onClick={() => setRequired('')}>Retirer</button></p>
          </div>
        )}

        {error && <p className="p5-error" role="alert">
          {error.code === 'P2_STYLE_UNAVAILABLE' ? 'Ton profil de style Eya n’est pas prêt. Complète ton quiz ou ajoute des vêtements analysables dans My Closet.' : missingBackend ? 'La route M4 est indisponible : vérifie son installation et la session.' : (error.message || 'Impossible de générer les tenues.')}
        </p>}

        {result && (
          <div className="p5-results" aria-live="polite">
            {profileIsMock && <p className="p5-warning">Le moteur utilise un fournisseur de style non officiel : vérifie la configuration du backend (M4_PROFILE_PROVIDER=p2).</p>}
            {(result.warnings || []).filter(w => w.code === 'REQUIRED_ITEM_FORCED').map(w => <p key={w.code} className="p5-warning">{w.message}</p>)}
            {(result.outfits || []).map(o => (
              <article key={o.rank} className="p5-outfit">
                <header>
                  <span className="p5-rank">#{o.rank}</span>
                  <strong>{TEMPLATE_LABEL[o.template] || o.template}</strong>
                  <ScoreChip scores={o.scores} />
                </header>
                <div className="p5-pieces">
                  {(o.items || []).map(it => <Piece key={it.item_id || it.product_id} it={it} />)}
                  {(o.accessories || []).length > 0 && <span className="p5-plus" aria-hidden="true">+</span>}
                  {(o.accessories || []).map(it => <Piece key={it.item_id || it.product_id} it={it} />)}
                </div>
                <footer>
                  <span title="Moyenne des probabilités de compatibilité de chaque paire de pièces (M3)">paires {pct(o.scores?.compat_mean)}%</span>
                  <span title="Proximité avec le profil de style personnalisé Eya P2">ton style {pct(o.scores?.personalization)}%</span>
                  <span title="Adaptation à l'occasion et à la météo">contexte {pct(o.scores?.context)}%</span>
                  {o.evidence?.weakest_pair?.score != null && o.evidence.weakest_pair.score < WEAK_PAIR_MAX
                    ? <span title="La paire la moins compatible de la tenue (score M3 sous 30 %)">point faible : {SLOT_LABEL[o.evidence.weakest_pair.a] || o.evidence.weakest_pair.a} + {SLOT_LABEL[o.evidence.weakest_pair.b] || o.evidence.weakest_pair.b} ({pct(o.evidence.weakest_pair.score)}%)</span>
                    : <span title="Toutes les paires de pièces ont un score M3 d'au moins 30 %">aucun point faible marqué</span>}
                  {o.diversity === 'relaxed' && <em className="p5-badge">pièces partagées</em>}
                </footer>
                <M3Explain outfit={o} context={result.context} />
                <div className="p5-outfit-actions">
                  <button type="button" className="p5-btn" disabled={visualizingRank !== null} onClick={() => sendToMirror(o)}>
                    {visualizingRank === o.rank ? 'Génération du VTO…' : '✦ Visualize my look'}
                  </button>
                  <span className="p5-muted">Le rendu est préparé avant d’ouvrir My Mirror avec ta dernière photo disponible. Si tu n’as jamais fourni de photo, My Mirror te la demandera une fois puis générera le look. Sauvegarde ensuite le résultat dans My Looks.</span>
                </div>
              </article>
            ))}

            {!(result.outfits || []).length && <p className="p5-diagnosis">{result.diagnosis?.message || 'Aucune tenue complète disponible.'}</p>}
            {missingGaps.length > 0 && (
              <div className="p5-gaps">
                <span className="dm-closet-eyebrow">POUR CETTE TENUE, IL TE MANQUE</span>
                {missingGaps.map((g, i) => (
                  <p key={`${g.slot}-${i}`} className="p5-gap-summary">
                    <strong>{SLOT_LABEL[g.slot] || g.slot}</strong> —
                    {g.reason === 'none_owned' ? ' aucune pièce possédée' : ' aucune pièce adaptée au contexte'}
                  </p>
                ))}
                <p className="p5-muted">Explore les boutiques dans My Shops. Cette recherche n'ajoute aucun vêtement au Closet et ne génère pas de recommandation d'achat dans M4.</p>
                <button type="button" className="p5-btn" onClick={openShopsForGap}>Voir My Shops ↗</button>
              </div>
            )}
            {!(result.outfits || []).length && !missingGaps.length && (
              <div className="p5-gaps">
                <p className="p5-muted">Les pièces existent peut-être, mais aucune combinaison ne respecte les règles actuelles de M4.</p>
                <button type="button" className="p5-btn" onClick={openShopsForGap}>Explorer My Shops ↗</button>
              </div>
            )}

            <details className="p5-details">
              <summary>Avertissements et garde-robe ({result.wardrobe_report?.n_total ?? '?'} pièces)</summary>
              <ul>{(result.warnings || []).map(w => <li key={w.code}><code>{w.code}</code> {w.message}</li>)}</ul>
              <p className="p5-muted">{Object.entries(result.wardrobe_report?.counts || {}).map(([k, v]) => `${k}: ${v}`).join(' · ')}</p>
            </details>
          </div>
        )}
      </section>
    </div>
  );
}
