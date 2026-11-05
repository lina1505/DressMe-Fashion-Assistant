// Briques visuelles P5 partagées : pièce de garde-robe (photo P1), pièce produit (catalogue), libellés.
import { useEffect, useState } from 'react';
import { itemImageUrl } from '../api/dressmeApi';
import { SLOT_ICON, pct, scoreTitle } from './p5Format';
import './P5.css';

function PieceImage({ itemId, alt }) {
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    let objectUrl = null;
    setSrc(null); setFailed(false);
    if (!itemId) { setFailed(true); return () => {}; }
    itemImageUrl(itemId).then(url => { objectUrl = url; if (alive) setSrc(url); else URL.revokeObjectURL(url); })
      .catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [itemId]);
  if (failed) return <div className="p5-piece-img p5-piece-missing">?</div>;
  return src ? <img className="p5-piece-img" src={src} alt={alt} /> : <div className="p5-piece-img p5-shimmer" />;
}

export function Piece({ it }) {
  const isProduct = it.source === 'product';
  return (
    <div className={`p5-piece${isProduct ? ' p5-piece-product' : ''}`}>
      {isProduct
        ? <div className="p5-piece-img p5-piece-new" aria-hidden="true"><span>{SLOT_ICON[it.slot] || '✦'}</span><em className="p5-stamp">NOUVEAU</em></div>
        : <PieceImage itemId={it.item_id} alt={`${it.colour || ''} ${it.article || 'piece'}`} />}
      <small>{it.article || 'Piece'}</small>
      <span className="p5-piece-colour">{it.colour || ''}</span>
      {isProduct && <em className="p5-badge p5-badge-new">dans le catalogue</em>}
      {it.classification === 'defaulted' && (
        <em className="p5-badge p5-badge-warn"
            title="P1 a reconnu la famille de la pièce mais pas son type exact : M4 a choisi le type le plus courant. Corrige la catégorie dans My Closet pour un meilleur résultat.">
          type deviné
        </em>)}
      {it.classification === 'low_confidence' && (
        <em className="p5-badge" title="P1 a détecté la catégorie avec une confiance faible : vérifie-la dans My Closet.">à vérifier</em>)}
    </div>
  );
}

export function ScoreChip({ scores }) {
  return (
    <span className="p5-total" title={scoreTitle(scores)}>
      <small>reco</small> {pct(scores?.total)}<small>/100</small>
    </span>
  );
}
