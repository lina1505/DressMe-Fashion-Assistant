// Shared P5 item image rendering, badges and recommendation score. Business logic unchanged.
import { useEffect, useState } from 'react';
import { itemImageUrl } from '../api/dressmeApi';
import { SLOT_ICON, pct, scoreTitle } from './ShopFormat';
import './P5.css';

function PieceImage({ itemId, alt }) {
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    itemImageUrl(itemId).then(url => alive && setSrc(url)).catch(() => alive && setFailed(true));
    return () => { alive = false; };
  }, [itemId]);
  if (failed) return <div className="p5-piece-img p5-piece-missing">?</div>;
  return src ? <img className="p5-piece-img" src={src} alt={alt} /> : <div className="p5-piece-img p5-shimmer" />;
}

export function Piece({ it }) {
  const isProduct = it.source === 'product';
  return (
    <div className={`p5-piece${isProduct ? ' p5-piece-product' : ''}`}>
      {isProduct
        ? <div className="p5-piece-img p5-piece-new" aria-hidden="true"><span>{SLOT_ICON[it.slot] || '✦'}</span><em className="p5-stamp">NEW</em></div>
        : <PieceImage itemId={it.item_id} alt={`${it.colour} ${it.article}`} />}
      <small>{it.article}</small>
      <span className="p5-piece-colour">{it.colour}</span>
      {isProduct && <em className="p5-badge p5-badge-new">In local shops</em>}
      {it.classification === 'defaulted' && (
        <em className="p5-badge p5-badge-warn" title="This item's category was estimated. You can correct it in My Closet.">Category estimated</em>)}
      {it.classification === 'low_confidence' && (
        <em className="p5-badge" title="Check this item's category in My Closet if the suggestion seems inaccurate.">Check category</em>)}
    </div>
  );
}
export function ScoreChip({ scores }) {
  return <span className="p5-total" title={scoreTitle(scores)}><small>match</small> {pct(scores.total)}<small>/100</small></span>;
}
