// Cards shown under Cher's messages. Every value comes from the backend (built from real tool results); nothing is computed here.
import { ArrowRight, ExternalLink, Shirt, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';
import ClosetThumb from './ClosetThumb';
import './ChatCards.css';

const VERDICT = {
  'Recommended': { tone: 'yes', label: 'Go for it' },
  'Think Twice': { tone: 'maybe', label: 'Think twice' },
  'Not Recommended': { tone: 'no', label: 'Skip it' },
};
const RULE = {
  near_duplicate_cap: 'Very similar to something you own',
  budget_gate: 'Over your remaining budget',
  low_photo_confidence_cap: 'Picture not clear enough',
  missing_signal_cap: 'Some of your data is missing',
};
const SOURCE = { catalog: 'From the shop', photo: 'Your photo', link: 'Your link' };
const tnd = x => `${Math.round(x)} TND`;
const safeUrl = u => { try { const p = new URL(u); return p.protocol === 'http:' || p.protocol === 'https:' ? p.href : null; } catch { return null; } };
const hostOf = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return ''; } };

function Pill({ verdict, score }) {
  const v = VERDICT[verdict] || VERDICT['Think Twice'];
  return <span className={`cc-pill cc-${v.tone}`}>{v.label}{score != null && <b>{score}</b>}</span>;
}

function ProductImage({ src, alt }) {
  return src
    ? <img className="cc-img" src={src} alt={alt} referrerPolicy="no-referrer" loading="lazy" />
    : <div className="cc-img cc-img-empty">✦</div>;
}

function Flags({ rules = [], degraded = [] }) {
  const items = rules.map(r => RULE[r]).filter(Boolean);
  if (degraded.length) items.push('Provisional verdict');
  return items.length ? <div className="cc-flags">{items.map(t => <span key={t}>{t}</span>)}</div> : null;
}

function OutfitCard({ card, onView }) {
  return (
    <div className="cher-outfit-card cc-outfit">
      <div className="cher-outfit-heading">
        <h3><span className="cher-star">✦</span> {card.title}</h3>
        <span className="cher-closet-tag"><Shirt size={14} /> {card.uses_new_piece ? 'With a new piece' : 'From your closet'}</span>
      </div>
      <div className="cc-pieces" aria-label="Outfit pieces">
        {card.pieces.map((p, i) => (
          <div className="cc-piece" key={`${p.item_id || p.product_id}-${i}`}>
            {p.source === 'closet' && p.item_id
              ? <ClosetThumb itemId={p.item_id} className="cc-thumb" alt={p.label} />
              : <div className="cc-thumb cc-thumb-new"><ProductImage src={safeUrl(p.image_url) || (p.image_url || '').startsWith('data:image/') ? p.image_url : ''} alt={p.label} /><em>NEW</em></div>}
            <small title={p.label}>{p.label}</small>
            {p.price_tnd != null && <small className="cc-price">{tnd(p.price_tnd)}</small>}
          </div>
        ))}
      </div>
      {card.occasion && (
        <p className={`cc-occ ${card.occasion_verified ? 'cc-occ-ok' : 'cc-occ-no'}`}>
          {card.occasion_verified ? `✓ Checked for ${card.occasion}` : `Everyday look · not checked for ${card.occasion}`}
        </p>
      )}
      <div className="cc-outfit-foot">
        <span className="cc-score">Match <b>{card.score_pct}</b></span>
        {card.mirror_item_ids?.length > 0 && (
          <button className="cher-yellow-btn cc-view" onClick={() => onView(card)}>View outfit <ArrowRight size={16} /></button>
        )}
      </div>
    </div>
  );
}

function ProductCard({ card }) {
  const url = safeUrl(card.url);
  return (
    <div className="cc-card cc-product">
      <ProductImage src={safeUrl(card.image_url)} alt={card.title} />
      <div className="cc-body">
        <h4 title={card.title}>{card.title}</h4>
        <p className="cc-meta">{card.brand && <>{card.brand} · </>}<b>{tnd(card.price_tnd)}</b></p>
        <Pill verdict={card.verdict} score={card.score_pct} />
        {card.reasons?.[0] && <p className="cc-reason">{card.reasons[0]}</p>}
        <div className="cc-actions">
          <Link className="cc-link" to={`/should-i-buy?product=${encodeURIComponent(card.product_id)}`}>Should I buy this? <Sparkles size={13} /></Link>
          {url && <a className="cc-link cc-ghost" href={url} target="_blank" rel="noopener noreferrer">Shop <ExternalLink size={12} /></a>}
        </div>
      </div>
    </div>
  );
}

function VerdictCard({ card }) {
  const v = VERDICT[card.verdict] || VERDICT['Think Twice'];
  const url = safeUrl(card.url);
  const img = card.image_url?.startsWith('data:image/') ? card.image_url : safeUrl(card.image_url);
  return (
    <div className={`cc-card cc-verdict cc-border-${v.tone}`}>
      <div className="cc-verdict-head">
        <ProductImage src={img} alt={card.title} />
        <div className="cc-body">
          <span className="cc-source">{SOURCE[card.source]}{url && <> · {hostOf(url)}</>}</span>
          <h4 title={card.title}>{card.title}</h4>
          <p className="cc-meta"><b>{tnd(card.price_tnd)}</b>{card.price_note && <> · <em>{card.price_note}</em></>}</p>
          <Pill verdict={card.verdict} score={card.score_pct} />
        </div>
      </div>
      <Flags rules={card.rules_triggered} degraded={card.degraded_signals} />
      <ul className="cc-reasons">{card.reasons.map(r => <li key={r}>{r}</li>)}</ul>
      {card.features && (
        <div className="cc-bars">
          {[['Style', card.features.style_fit_pct], ['Outfits', card.features.outfit_value_pct], ['Variety', 100 - (card.features.similarity_to_closet_pct ?? 0)]].map(([l, x]) => (
            <div key={l} className="cc-bar"><span>{l}</span><div><i style={{ width: `${x}%` }} /></div><b>{x}</b></div>
          ))}
        </div>
      )}
      {card.product_id && <Link className="cc-link" to={`/should-i-buy?product=${encodeURIComponent(card.product_id)}`}>Open the full verdict <ArrowRight size={13} /></Link>}
    </div>
  );
}

function GapsCard({ card }) {
  const m = card.missing_for_occasion;
  const empty = !card.isolated.length && !card.coverage.length && !m;
  return (
    <div className="cc-card cc-gaps">
      <h4>What your closet is missing</h4>
      {card.coverage.length > 0 && <ul className="cc-reasons">{card.coverage.map(c => <li key={c}>{c}</li>)}</ul>}
      {card.isolated.length > 0 && (
        <><p className="cc-sub">Pieces that go with nothing else yet</p>
        <ul className="cc-reasons">{card.isolated.map((p, i) => <li key={i}>{p.label}</li>)}</ul></>
      )}
      {m && <p className="cc-sub">For a {m.occasion} look: {m.closet_can_make_an_outfit ? 'your closet can already make one.' : `missing ${m.missing_slots.join(', ') || 'a few pieces'}.`}</p>}
      {empty && <p className="cc-sub">No isolated pieces — but that does not mean your closet is complete.</p>}
      {card.suggestions.length > 0 && <div className="cc-mini">{card.suggestions.map(s => <ProductCard key={s.product_id} card={s} />)}</div>}
      <Link className="cc-link" to="/shop">Browse the shop <ArrowRight size={13} /></Link>
    </div>
  );
}

function BundleCard({ card }) {
  return (
    <div className="cc-card cc-bundle">
      <h4>Best combination for your budget</h4>
      <div className="cc-mini">{card.items.map(p => <ProductCard key={p.product_id} card={p} />)}</div>
      <p className="cc-meta">Total <b>{tnd(card.total_tnd)}</b> of {tnd(card.max_budget)}</p>
    </div>
  );
}

export default function ChatCard({ card, onViewOutfit }) {
  switch (card.type) {
    case 'outfit': return <OutfitCard card={card} onView={onViewOutfit} />;
    case 'product': return <ProductCard card={card} />;
    case 'verdict': return <VerdictCard card={card} />;
    case 'gaps': return <GapsCard card={card} />;
    case 'bundle': return <BundleCard card={card} />;
    default: return null;
  }
}
