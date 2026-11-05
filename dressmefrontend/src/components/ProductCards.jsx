// Cartes produits M6A (P5). Un produit mock n'a ni image ni lien d'achat : il est marqué « Demo ».
// « Tester ✦ » ouvre OutfitGain sous la carte (pièces de tenue uniquement) ; showGain=false le masque.
import { Fragment, useState } from 'react';
import OutfitGainPanel from './OutfitGainPanel';
import { SLOT_ICON } from './p5Format';
import './P5.css';

// Photo réelle du produit (catalogue P3) ; icône si pas d'image ou si elle ne charge pas (catalogue démo).
function ProductVisual({ p }) {
  const [broken, setBroken] = useState(false);
  const photo = p.image_url && !broken;
  return (
    <div className="p5-product-visual" aria-hidden="true" style={photo ? { background: '#fff', overflow: 'hidden' } : undefined}>
      {photo
        ? <img src={p.image_url} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)}
               style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
        : <span>{SLOT_ICON[p.slot] || '✦'}</span>}
      {p.is_mock && <em className="p5-stamp">DEMO</em>}
    </div>
  );
}

export default function ProductCards({ products, compact = false, gainContexts = null, showGain = true }) {
  const [open, setOpen] = useState(null);
  if (!products?.length) return null;
  return (
    <div className={`p5-products ${compact ? 'p5-products-compact' : ''}`}>
      {products.map(p => (
        <Fragment key={p.product_id}>
          <article className={`p5-product${open === p.product_id ? ' p5-product-open' : ''}`}>
            <ProductVisual p={p} />
            <div className="p5-product-body">
              <strong title={p.title}>{p.title || 'Article'}</strong>
              <small>{p.article} · {p.colour}{p.season ? ` · ${p.season}` : ''}</small>
              <div className="p5-product-meta">
                <span className="p5-price">{Number.isFinite(Number(p.price_tnd)) ? Math.round(Number(p.price_tnd)) : '—'} TND{p.is_mock && <sup>*</sup>}</span>
              </div>
              <small className="p5-retailer">{p.retailer}</small>
              {p.purchase_url && <a className="p5-link" href={p.purchase_url} target="_blank" rel="noreferrer">Voir chez {p.retailer} ↗</a>}
              {showGain && (p.usable_by_m4 && p.slot
                ? <button type="button" className="p5-btn p5-btn-small p5-btn-ghost" aria-expanded={open === p.product_id}
                          title="Combien de tenues ce produit crée avec ta garde-robe (OutfitGain)"
                          onClick={() => setOpen(open === p.product_id ? null : p.product_id)}>
                    {open === p.product_id ? 'Masquer' : 'Tester ✦'}
                  </button>
                : <small className="p5-muted" title="Accessoire ou fiche sans saison : M4 ne peut pas le tester dans une tenue">hors tenues</small>)}
            </div>
          </article>
          {open === p.product_id && (
            <div className="p5-gain-row">
              <OutfitGainPanel key={p.product_id} product={p} contexts={gainContexts} onClose={() => setOpen(null)} />
            </div>
          )}
        </Fragment>
      ))}
      {products.some(p => p.is_mock) && <p className="p5-footnote">* Catalogue de démonstration : prix, boutiques et stock fictifs, aucun lien d'achat.</p>}
    </div>
  );
}
