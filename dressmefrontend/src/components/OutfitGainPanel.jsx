// OutfitGain (P5 -> P6) : ce qu'un produit apporte à la garde-robe de l'utilisateur.
// Aucune décision d'achat ici : c'est un signal (le verdict appartient à P6).
import { useEffect, useState } from 'react';
import { outfitGain } from '../api/dressmeApi';
import { Piece, ScoreChip } from './P5Pieces';
import { TEMPLATE_LABEL, contextLabel, pct } from './p5Format';
import './P5.css';

function ContextLine({ c }) {
  if (c.blocked) {
    return <li className="p5-gain-ctx p5-gain-blocked"><strong>{contextLabel(c.context)}</strong><span>pas adapté à ce contexte</span></li>;
  }
  if (c.n_new === 0) {
    return <li className="p5-gain-ctx p5-gain-none"><strong>{contextLabel(c.context)}</strong><span>aucune tenue valide avec cette pièce</span></li>;
  }
  return (
    <li className="p5-gain-ctx">
      <strong>{contextLabel(c.context)}</strong>
      <span>
        <b>+{c.n_new}</b> tenue{c.n_new > 1 ? 's' : ''}
        {c.n_before === 0 ? <em className="p5-badge p5-badge-new">nouveau contexte !</em> : <> (tu en as {c.n_before})</>}
      </span>
      {c.best_score != null && <span className="p5-muted">meilleure : {pct(c.best_score)}/100</span>}
    </li>
  );
}

export default function OutfitGainPanel({ product, contexts = null, onClose }) {
  const [state, setState] = useState({ loading: true, error: null, data: null });
  const ctxKey = JSON.stringify(contexts);   // clé stable : un nouveau tableau identique ne relance pas l'appel

  useEffect(() => {
    let alive = true;
    const ctx = JSON.parse(ctxKey);
    outfitGain({ candidate_product_id: product.product_id, top_k: 3, ...(ctx && { contexts: ctx }) })
      .then(data => alive && setState({ loading: false, error: null, data }))
      .catch(error => alive && setState({ loading: false, error, data: null }));
    return () => { alive = false; };
  }, [product.product_id, ctxKey]);

  const d = state.data;
  const best = d?.per_context?.filter(c => c.outfits?.length).sort((a, b) => (b.best_score || 0) - (a.best_score || 0))[0];
  const usefulIn = d ? (d.per_context || []).filter(c => c.n_new > 0).length : 0;

  return (
    <section className="p5-gain" aria-live="polite">
      <header className="p5-gain-head">
        <span className="dm-closet-eyebrow">AVEC TA GARDE-ROBE</span>
        <button type="button" className="p5-gain-close" onClick={onClose} aria-label="Fermer">×</button>
      </header>
      <strong className="p5-gain-title">{product.title}</strong>

      {state.loading && <p className="p5-muted">Je teste cette pièce avec tes vêtements…</p>}
      {state.error && <p className="p5-error"><strong>{state.error.code || "ERROR"}</strong> — {state.error.message}</p>}

      {d && (
        <>
          <div className="p5-gain-summary">
            <div className="p5-gain-meter" title="OutfitGain : part des tenues que la pièce rend possibles + qualité de ces tenues, en moyenne sur les contextes testés">
              <span style={{ width: `${pct(d.gain)}%` }} />
            </div>
            <p>
              <b>Potentiel tenues : {pct(d.gain)}/100</b> · utile dans {usefulIn} contexte{usefulIn > 1 ? 's' : ''} sur {(d.per_context || []).length}
              {d.unlocks_new_context && <em className="p5-badge p5-badge-new">débloque un contexte</em>}
            </p>
          </div>
          <ul className="p5-gain-list">{(d.per_context || []).map((c, k) => <ContextLine key={k} c={c} />)}</ul>

          {best && (
            <div className="p5-gain-best">
              <div className="p5-gain-best-head">
                <span>Meilleure tenue · {contextLabel(best.context)} · {TEMPLATE_LABEL[best.outfits[0].template] || best.outfits[0].template}</span>
                <ScoreChip scores={best.outfits[0].scores} />
              </div>
              <div className="p5-pieces">{best.outfits[0].items.map(it => <Piece key={it.item_id || it.product_id} it={it} />)}</div>
            </div>
          )}
          <p className="p5-sources">
            Signal pour la décision d'achat (P6) — pas un verdict.
          </p>
        </>
      )}
    </section>
  );
}
