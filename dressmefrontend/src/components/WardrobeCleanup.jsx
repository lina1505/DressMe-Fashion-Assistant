// « My Wardrobe cleanup » (M3, P2) : paires d'articles redondants dans la garde-robe (doublons et pièces très proches).
// Les scores viennent de /m3/wardrobe/cleanup (même similarité et mêmes seuils par catégorie que /m3/redundancy).
import { useEffect, useMemo, useState } from 'react';
import { wardrobeCleanup } from '../api/m3Api';
import SimilarityWhy from './SimilarityWhy';
import './P5.css';
import './M3.css';

const LEVELS = [[0.5, 'Close look-alikes'], [0.75, 'Only near-duplicates']];
const pretty = s => (s || '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
const pct = x => `${Math.round(x * 100)}%`;

function Thumb({ item }) {
  return (
    <figure className="m3-cl-thumb">
      {item?.image ? <img src={item.image} alt={item.name} /> : <span>?</span>}
      <figcaption>{item?.name || 'Unknown piece'}</figcaption>
    </figure>
  );
}

export default function WardrobeCleanup({ items = [], onClose }) {
  const [minRed, setMinRed] = useState(0.5);
  const [why, setWhy] = useState(null);
  const [state, setState] = useState({ key: null, error: null, data: null });
  const byId = useMemo(() => Object.fromEntries(items.map(it => [String(it.id), it])), [items]);
  const ids = useMemo(() => items.map(it => it.id).slice(0, 300), [items]);
  const reqKey = `${minRed}|${ids.join(',')}`;

  useEffect(() => {
    if (ids.length < 2) return undefined;
    let alive = true;
    wardrobeCleanup({ item_ids: ids, min_redundancy: minRed })
      .then(data => alive && setState({ key: reqKey, error: null, data }))
      .catch(error => alive && setState({ key: reqKey, error, data: null }));
    return () => { alive = false; };
  }, [ids, minRed, reqKey]);

  const loading = ids.length >= 2 && state.key !== reqKey;
  const data = state.data;
  const dups = data?.pairs?.filter(p => p.status === 'duplicate') || [];
  const similar = data?.pairs?.filter(p => p.status === 'similar') || [];

  const pairCard = p => (
    <article key={`${p.item_a}-${p.item_b}`} className={`m3-cl-pair ${p.status === 'duplicate' ? 'is-dup' : ''}`}>
      <div className="m3-cl-photos">
        <Thumb item={byId[p.item_a]} />
        <span className="m3-cl-eq" aria-hidden="true">{p.status === 'duplicate' ? '=' : '≈'}</span>
        <Thumb item={byId[p.item_b]} />
      </div>
      <div className="m3-cl-meta">
        <span className={`m3-band ${p.status === 'duplicate' ? 'm3-band-low' : 'm3-band-medium'}`}>
          {p.status === 'duplicate' ? 'Likely duplicate' : 'Very similar'}
        </span>
        <span className="m3-cl-score" title="Redundancy: 100% = at or above this category's duplicate threshold">
          <strong>{pct(p.redundancy)}</strong> redundant
        </span>
        <small>{pretty(p.category)}</small>
        {p.color_compatible === false && <small className="m3-cl-note">Different colours: kept as “similar”, not a duplicate.</small>}
        {!p.threshold_reliable && <small className="m3-cl-note">Soft signal: the duplicate threshold for this category is less reliable.</small>}
        <button type="button" className="m3-why m3-cl-why" aria-expanded={why === `${p.item_a}-${p.item_b}`}
                onClick={() => setWhy(w => w === `${p.item_a}-${p.item_b}` ? null : `${p.item_a}-${p.item_b}`)}>
          {why === `${p.item_a}-${p.item_b}` ? 'Hide' : 'Why?'} <span aria-hidden="true">✦</span>
        </button>
      </div>
      {why === `${p.item_a}-${p.item_b}` && <SimilarityWhy a={p.item_a} b={p.item_b} />}
    </article>
  );

  return (
    <div className="dm-closet-modal-scrim" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <section className="dm-closet-modal p5-modal" role="dialog" aria-modal="true" aria-label="My Wardrobe cleanup">
        <button className="dm-closet-modal-close" onClick={onClose} aria-label="Close">×</button>
        <span className="dm-closet-eyebrow">DRESSME / CLEAN UP</span>
        <h2>My Wardrobe <em className="p5-pink">cleanup</em></h2>
        <p className="m3-cl-intro">Pieces that look alike in your Closet, compared within the same category.</p>

        <div className="m3-cl-levels" role="group" aria-label="Detection level">
          {LEVELS.map(([v, label]) => (
            <button key={v} type="button" className={minRed === v ? 'on' : ''} aria-pressed={minRed === v} onClick={() => setMinRed(v)}>{label}</button>
          ))}
        </div>

        {ids.length < 2 && <p className="p5-muted m3-cl-empty">Add at least two pieces to your Closet to check for look-alikes.</p>}
        {loading && <p className="p5-muted m3-cl-empty">Comparing your pieces…</p>}
        {state.error && !loading && <p className="p5-error"><strong>{state.error.code || 'M3_ERROR'}</strong> — {state.error?.status === 503 ? 'Le modèle M3 n’est pas disponible. Vérifie ses poids et son état.' : state.error.message}</p>}

        {data && !loading && (
          <div aria-live="polite">
            <div className="m3-cl-summary">
              <div><strong>{data.n_items}</strong><small>pieces checked</small></div>
              <div><strong>{dups.length}</strong><small>likely duplicates</small></div>
              <div><strong>{similar.length}</strong><small>very similar pairs</small></div>
            </div>

            {(data.pairs || []).length === 0 && <p className="m3-cl-empty"><span>✧</span> No look-alikes found — every piece brings something different.</p>}
            {dups.length > 0 && <><h3 className="m3-cl-h">Likely duplicates</h3>{dups.map(pairCard)}</>}
            {similar.length > 0 && <><h3 className="m3-cl-h">Very similar</h3>{similar.map(pairCard)}</>}

          </div>
        )}
      </section>
    </div>
  );
}
