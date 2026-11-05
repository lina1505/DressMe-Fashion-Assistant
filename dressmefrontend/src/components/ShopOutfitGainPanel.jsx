// OutfitGain: existing computation and API request are unchanged. English-only interface.
import { useEffect, useState } from 'react';
import { outfitGain } from '../api/dressmeApi';
import { Piece, ScoreChip } from './ShopP5Pieces';
import { TEMPLATE_LABEL, contextLabel, pct } from './ShopFormat';
import './P5.css';

function ContextLine({ c }) {
  if (c.blocked) {
    return <li className="p5-gain-ctx p5-gain-blocked"><strong>{contextLabel(c.context)}</strong><span>Not a good fit for this occasion or weather</span></li>;
  }
  if (c.n_new === 0) {
    return <li className="p5-gain-ctx p5-gain-none"><strong>{contextLabel(c.context)}</strong><span>No new outfit combinations for this setting</span></li>;
  }
  return (
    <li className="p5-gain-ctx">
      <strong>{contextLabel(c.context)}</strong>
      <span>
        <b>+{c.n_new}</b> new outfit{c.n_new > 1 ? 's' : ''}
        {c.n_before === 0 ? <em className="p5-badge p5-badge-new">New occasion!</em> : <> (you already have {c.n_before})</>}
      </span>
      {c.best_score != null && <span className="p5-muted">Best match: {pct(c.best_score)}/100</span>}
    </li>
  );
}

export default function OutfitGainPanel({ product, contexts = null, onClose }) {
  const [state, setState] = useState({ loading: true, error: null, data: null });
  const ctxKey = JSON.stringify(contexts);
  useEffect(() => {
    let alive = true;
    const ctx = JSON.parse(ctxKey);
    outfitGain({ candidate_product_id: product.product_id, top_k: 3, ...(ctx && { contexts: ctx }) })
      .then(data => alive && setState({ loading: false, error: null, data }))
      .catch(error => alive && setState({ loading: false, error, data: null }));
    return () => { alive = false; };
  }, [product.product_id, ctxKey]);

  const d = state.data;
  const best = d?.per_context.filter(c => c.outfits.length).sort((a, b) => b.best_score - a.best_score)[0];
  const usefulIn = d ? d.per_context.filter(c => c.n_new > 0).length : 0;

  return (
    <section className="p5-gain" aria-live="polite">
      <header className="p5-gain-head">
        <span className="dm-closet-eyebrow">WITH YOUR EXISTING WARDROBE</span>
        <button type="button" className="p5-gain-close" onClick={onClose} aria-label="Close">×</button>
      </header>
      <strong className="p5-gain-title">{product.title}</strong>
      {state.loading && <p className="p5-muted">Checking how this piece works with your clothes…</p>}
      {state.error && <p className="p5-error">Could not check outfit combinations right now. Please try again.</p>}
      {d && (
        <>
          <div className="p5-gain-summary">
            <div className="p5-gain-meter" title="Outfit potential: combines the number of new outfits and their average quality across tested settings">
              <span style={{ width: `${pct(d.gain)}%` }} />
            </div>
            <p>
              <b>Outfit potential: {pct(d.gain)}/100</b> · Useful in {usefulIn} out of {d.per_context.length} settings
              {d.unlocks_new_context && <em className="p5-badge p5-badge-new">Adds a new occasion</em>}
            </p>
          </div>
          <ul className="p5-gain-list">{d.per_context.map((c, k) => <ContextLine key={k} c={c} />)}</ul>
          {best && (
            <div className="p5-gain-best">
              <div className="p5-gain-best-head">
                <span>Best outfit · {contextLabel(best.context)} · {TEMPLATE_LABEL[best.outfits[0].template] || best.outfits[0].template}</span>
                <ScoreChip scores={best.outfits[0].scores} />
              </div>
              <div className="p5-pieces">{best.outfits[0].items.map(it => <Piece key={it.item_id || it.product_id} it={it} />)}</div>
            </div>
          )}
          <p className="p5-sources">This is guidance about outfit possibilities, not a recommendation to buy.</p>
        </>
      )}
    </section>
  );
}
