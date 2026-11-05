// M5: gaps = compatibilité M3, produits = compatibilité M3 + vrai StyleMatch Eya P2.
// Jamais de VTO de produits, panier, checkout ou ajout automatique au Closet.
import { useEffect, useMemo, useState } from 'react';
import { wardrobeGaps } from '../api/m3Api';
import './P5.css';
import './M3.css';

const pct = n => Number.isFinite(Number(n)) ? `${Math.round(Number(n) * 100)}%` : '—';
const label = s => (s || 'piece').replace(/_/g, ' ');

function reason(g) {
  if (g.best_wardrobe_compat == null) return `Aucun vêtement de catégorie complémentaire dans ton Closet.`;
  if (!g.n_wardrobe_partners) return `Aucun partenaire compatible détecté (meilleur score : ${pct(g.best_wardrobe_compat)}).`;
  return `Seulement ${g.n_wardrobe_partners} partenaire(s) compatible(s).`;
}

export default function WardrobeGaps({ items = [], onClose }) {
  const [budget, setBudget] = useState('');
  const [state, setState] = useState({ loading: true, error: null, data: null });
  const byId = useMemo(() => new Map(items.map(it => [String(it.id), it])), [items]);
  useEffect(() => {
    let active = true;
    setState({ loading: true, error: null, data: null });
    wardrobeGaps({ budget: budget === '' ? null : Number(budget) })
      .then(data => { if (active) setState({ loading: false, error: null, data }); })
      .catch(error => { if (active) setState({ loading: false, error, data: null }); });
    return () => { active = false; };
  }, [budget]);
  const { data, loading, error } = state;
  return (
    <div className="dm-closet-modal-scrim" onMouseDown={e => { if (e.target === e.currentTarget) onClose?.(); }}>
      <section className="dm-closet-modal p5-modal" role="dialog" aria-modal="true" aria-label="Find wardrobe gaps">
        <button className="dm-closet-modal-close" onClick={onClose} aria-label="Close">×</button>
        <span className="dm-closet-eyebrow">DRESSME / GAP FINDER</span>
        <h2>Find your <em className="p5-pink">gaps</em></h2>
        <p className="m3-cl-intro">Repère les pièces qui manquent de combinaisons. Les suggestions de boutique ne sont jamais ajoutées automatiquement à ton Closet.</p>
        <label className="p5-gap-budget-label">Budget maximal par produit (TND, facultatif)
          <input type="number" min="0" step="10" value={budget} onChange={e => setBudget(e.target.value)} placeholder="Sans limite" />
        </label>
        {loading && <p className="p5-muted m3-cl-empty">Comparaison des pièces et du catalogue…</p>}
        {error && <p className="p5-error" role="alert">{error.status === 404
          ? 'Le backend Gap Detection M5 n’est pas encore intégré. M3 reste disponible dans My Wardrobe cleanup.'
          : error.status === 503 ? 'M5 ou le catalogue n’est pas disponible : vérifier M3 et les vecteurs du catalogue.'
          : error.message}</p>}
        {data && !loading && <div aria-live="polite">
          <div className="m3-cl-summary">
            <div><strong>{data.n_items_checked ?? 0}</strong><small>pièces analysées</small></div>
            <div><strong>{data.matched_item_ids?.length ?? 0}</strong><small>avec partenaires</small></div>
            <div><strong>{data.gaps?.length ?? 0}</strong><small>gaps</small></div>
          </div>
          <p className="p5-sources">
            Diagnostic : compatibilité Siamese M3. Recommandations : M3 + style Eya P2.
            {data.style_status === 'ready' ? ' Le style de ton profil est pris en compte.'
              : data.style_status === 'revision_mismatch' ? ' Profil non pris en compte : révision FashionSigLIP incompatible.'
              : ' Profil personnel indisponible : classement selon la compatibilité uniquement.'}
            {' '}Les articles sont proposés par des boutiques externes, sans achat ni essayage dans DressMe.
          </p>
          <div className="m3-gap" aria-label="Wardrobe coverage">
            <h3 style={{ marginTop: 0 }}>Wardrobe coverage</h3>
            <p className="p5-sources">Catégories absentes selon les attributs P1 du Closet. Information seulement : ce ne sont pas des achats obligatoires, ni des gaps de compatibilité.</p>
            {data.wardrobe_coverage?.length ? data.wardrobe_coverage.map(notice => (
              <div key={notice.code} style={{ marginBottom: '0.75rem' }}>
                <strong>{notice.title}</strong>
                <p className="p5-muted" style={{ margin: '0.25rem 0 0' }}>{notice.description}</p>
              </div>
            )) : <p className="p5-muted">Aucune absence prioritaire repérée parmi les catégories examinées.</p>}
          </div>
          {!data.gaps?.length && <p className="m3-cl-empty">✧ Aucune pièce isolée selon la règle de compatibilité M3.</p>}
          {(data.gaps || []).map(g => {
            const own = byId.get(String(g.item_id));
            return <article key={g.item_id} className="m3-gap">
              <div className="m3-gap-head">
                <figure className="m3-cl-thumb">
                  {own?.image ? <img src={own.image} alt={own.name || 'My Closet piece'} /> : <span>✧</span>}
                  <figcaption>{own?.name || label(g.category)}</figcaption>
                </figure>
                <div className="m3-cl-meta">
                  <strong className="m3-gap-why">{reason(g)}</strong>
                  <small>{g.suggestions?.length ? `${g.suggestions.length} produit(s) compatible(s) proposés` : 'Aucun produit compatible disponible'}</small>
                </div>
              </div>
              {!!g.suggestions?.length && <div className="m3-gap-products">
                {g.suggestions.map(p => <a key={p.product_id} className="m3-gap-product"
                  href={p.url || undefined} target="_blank" rel="noopener noreferrer"
                  aria-disabled={!p.url} onClick={e => { if (!p.url) e.preventDefault(); }}>
                  {p.image_url && <img src={p.image_url} alt={p.title || 'Produit'} loading="lazy" referrerPolicy="no-referrer" onError={e => { e.currentTarget.style.display = 'none'; }} />}
                  <span className="m3-gap-compat">{pct(p.compatibility)} compatibilité M3</span>
                  {data.style_status === 'ready' && p.style_match != null &&
                    <small>Affinité stylistique : {pct(p.style_match)} (Eya P2)</small>}
                  <strong>{p.title || 'Produit'}</strong>
                  <small>{[p.brand, label(p.category)].filter(Boolean).join(' · ')}</small>
                  <b>{Number.isFinite(Number(p.price_tnd)) ? `${Number(p.price_tnd).toFixed(1)} TND` : 'Prix inconnu'} · Voir en boutique ↗</b>
                </a>)}
              </div>}
            </article>;
          })}
        </div>}
      </section>
    </div>
  );
}
