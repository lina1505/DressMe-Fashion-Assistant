// DressMe — Should I Buy this? (P6).
//  - From the Shop: the card links to /should-i-buy?product=ID. The backend already knows the product's name,
//    price and image, so the page asks nothing and shows the verdict straight away.
//  - Without ?product: the user can paste the link of a product page from any web shop (price, title and picture are
//    read by the server), or check a photo taken in a store (price needed: it is not in any catalog).
// The verdict, score and reasons all come from the backend (/api/purchase/should-i-buy); nothing is computed here.
import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import ClosetThumb from '../components/ClosetThumb';
import { shouldIBuyLink, shouldIBuyPhoto, shouldIBuyProduct } from '../services/purchase';
import './ShouldIBuyPage.css';

const VERDICT = {
  'Recommended': { tone: 'yes', label: 'Go for it', blurb: 'This piece suits your style, works with your closet and fits your budget.' },
  'Think Twice': { tone: 'maybe', label: 'Think twice', blurb: 'There are good points, but something deserves a second look first.' },
  'Not Recommended': { tone: 'no', label: 'Skip it', blurb: 'This piece does not look like a good match for you right now.' },
};
const RULE = {
  near_duplicate_cap: 'Very similar to something you own',
  budget_gate: 'Over your remaining budget',
  low_photo_confidence_cap: 'Picture not clear enough',
  missing_signal_cap: 'Some of your data is missing',
};
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const hostOf = url => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return 'the website'; } };
const pct = x => Math.round((x ?? 0) * 100);

// Codes whose server message is already written for the user (link problems).
const LINK_CODES = new Set(['bad_link', 'link_unreachable', 'no_product_found', 'link_image_unusable', 'rate_limited']);

function friendlyError(error, mode) {
  const code = error?.guidance?.code;
  if (LINK_CODES.has(code) || (mode === 'link' && code === 'price_required')) return error.message;
  if (code === 'unknown_product') return 'We could not find this product in the catalog. Pick another one from the shop.';
  if (code === 'price_required') return 'Please enter the price you saw in the store.';
  if (code === 'bad_image') return 'We could not read this photo. Try another one.';
  if (code === 'image_too_large') return 'This photo is too large (10 MB max).';
  if (code === 'unsupported_category') return 'This kind of piece is not supported yet. Try a top, bottom, dress, jacket or pair of shoes.';
  if (error?.status === 401 || error?.status === 403) return 'Please sign in again.';
  if (error?.status === 503 || code === 'backend_unavailable') return 'Some of DressMe’s services are unavailable right now. Please try again in a moment.';
  return error?.message || 'Something went wrong. Please try again.';
}

function NewThumb({ candidate, previewUrl }) {
  const img = candidate?.image_url || previewUrl;
  return (
    <div className="sib-thumb sib-thumb-new">
      {img ? <img src={img} alt="" referrerPolicy="no-referrer" /> : <span>✦</span>}
      <em>THIS PIECE</em>
    </div>
  );
}

function Bar({ label, value, hint }) {
  return (
    <div className="sib-bar" title={hint}>
      <span>{label}</span>
      <div><i style={{ width: `${pct(value)}%` }} /></div>
      <b>{pct(value)}</b>
    </div>
  );
}

function Result({ data, previewUrl }) {
  const { decision: d, candidate: c } = data;
  const meta = VERDICT[d.verdict] || VERDICT['Think Twice'];
  const f = d.features;
  const styleMissing = d.degraded_signals.includes('style');
  return (
    <section className={`sib-result sib-${meta.tone}`} aria-live="polite">
      <div className="sib-verdict">
        <div className="sib-verdict-main">
          <span className="sib-eyebrow">✦ OUR ADVICE</span>
          <h2>{meta.label}</h2>
          <p>{meta.blurb}</p>
          <div className="sib-meter" title={`Overall score ${pct(d.score)}/100`}><i style={{ width: `${pct(d.score)}%` }} /></div>
          <small>Overall score {pct(d.score)}/100</small>
        </div>
        <div className="sib-candidate">
          {c.image_url || previewUrl ? <img src={c.image_url || previewUrl} alt="" referrerPolicy="no-referrer" /> : <div className="sib-candidate-ph">✦</div>}
          <div>
            <strong>{c.title || (c.category ? `Photo · ${c.category.toLowerCase()}` : 'Your piece')}</strong>
            <small>{[c.brand, c.category?.toLowerCase()].filter(Boolean).join(' · ')}</small>
            <b>{Math.round(c.price_tnd)} TND</b>
            {c.price_note && <small>{c.price_note}</small>}
            {/^https?:\/\//.test(c.url || '') && (
              <a className="sib-source" href={c.url} target="_blank" rel="noopener noreferrer">
                View on {hostOf(c.url)} ↗
              </a>
            )}
          </div>
        </div>
      </div>

      {(d.rules_triggered.length > 0 || d.degraded_signals.length > 0) && (
        <div className="sib-flags">
          {d.rules_triggered.map(r => <span key={r}>{RULE[r] || r}</span>)}
        </div>
      )}
      {styleMissing && (
        <p className="sib-notice">We do not know your taste yet. <Link to="/style-quiz">Take the style quiz</Link> for a more accurate verdict.</p>
      )}
      {d.degraded_signals.some(s => s !== 'style') && (
        <p className="sib-notice">Some of your closet data is still being analysed, so this verdict is provisional.</p>
      )}

      <div className="sib-grid">
        <div className="sib-card">
          <h3>Why</h3>
          <ul className="sib-reasons">{d.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </div>
        <div className="sib-card">
          <h3>The numbers</h3>
          {!styleMissing && <Bar label="Style match" value={f.style_fit} hint="How close this piece is to your taste profile" />}
          <Bar label="Outfit potential" value={f.outfit_gain} hint="How well it combines with what you already own" />
          <Bar label="Uniqueness" value={1 - f.redundancy} hint="Higher means nothing similar in your closet" />
          <Bar label="Closet need" value={f.gap_need} hint="Context only: does not change the score" />
          <p className="sib-budget">
            {f.remaining_budget == null
              ? <>No monthly budget set. <Link to="/profile">Set one in My Profile</Link>.</>
              : f.price > f.remaining_budget
                ? <>Over budget by <b>{Math.round(f.price - f.remaining_budget)} TND</b> ({Math.round(f.remaining_budget)} TND left this month).</>
                : <><b>{Math.round(f.remaining_budget - f.price)} TND</b> left this month after buying.</>}
          </p>
        </div>
      </div>

      {d.compatible_outfits.length > 0 && (
        <div className="sib-card sib-outfits">
          <h3>Outfits you could wear it in</h3>
          {d.compatible_outfits.map(o => (
            <div className="sib-outfit" key={o.outfit_id}>
              <div className="sib-outfit-pieces">
                {o.item_ids.map(id => UUID.test(id)
                  ? <ClosetThumb key={id} itemId={id} className="sib-thumb" />
                  : <NewThumb key={id} candidate={c} previewUrl={previewUrl} />)}
              </div>
              <span className="sib-chip">match {pct(o.score)}/100</span>
            </div>
          ))}
        </div>
      )}
      <p className="sib-disclaimer">This is guidance based on your closet, taste and budget. The decision is always yours.</p>
    </section>
  );
}

export default function ShouldIBuyPage() {
  const [params, setParams] = useSearchParams();
  const productId = params.get('product');
  const [file, setFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [photoPrice, setPhotoPrice] = useState('');
  const [tab, setTab] = useState('link');                      // 'link' | 'photo' | 'shop'
  const [linkUrl, setLinkUrl] = useState('');
  const [linkPrice, setLinkPrice] = useState('');
  const [showPrice, setShowPrice] = useState(false);          // user chose to type their own price
  const [state, setState] = useState({ loading: false, error: null, data: null });
  const latest = useRef(0);
  const ranFor = useRef(null);
  const resultRef = useRef(null);

  const run = async (fn) => {
    const id = ++latest.current;
    setState({ loading: true, error: null, data: null });
    try {
      const data = await fn();
      if (id === latest.current) setState({ loading: false, error: null, data });
    } catch (error) {
      if (id === latest.current) setState({ loading: false, error, data: null });
    }
  };

  // Coming from a Shop card (?product=ID): run the check immediately, no form. The ref avoids a second
  // request when React StrictMode re-runs effects in development.
  useEffect(() => {
    if (!productId) { ranFor.current = null; return; }
    if (ranFor.current === productId) return;
    ranFor.current = productId;
    run(() => shouldIBuyProduct(productId));
  }, [productId]);                                         // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (state.data || state.error) resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, [state.data, state.error]);
  useEffect(() => () => { if (previewUrl) URL.revokeObjectURL(previewUrl); }, [previewUrl]);

  const onFile = event => {
    const f = event.target.files?.[0];
    setFile(f || null);
    setPreviewUrl(f ? URL.createObjectURL(f) : null);
  };
  const submitPhoto = event => {
    event.preventDefault();
    if (!file || !photoPrice) return;
    run(() => shouldIBuyPhoto(file, photoPrice));
  };
  const submitLink = event => {
    event.preventDefault();
    if (!linkUrl.trim()) return;
    run(() => shouldIBuyLink(linkUrl, linkPrice));
  };
  const switchTab = next => {
    latest.current += 1;                                   // drop any answer still on its way
    setState({ loading: false, error: null, data: null });
    setTab(next);
  };
  const errorCode = state.error?.guidance?.code;
  const priceMissing = tab === 'link' && errorCode === 'price_required';
  const found = state.error?.guidance?.extracted;
  const checkAnother = () => {
    latest.current += 1;
    setState({ loading: false, error: null, data: null });
    setParams({});
  };

  return (
    <main className="sib-page">
      <nav className="sib-nav" aria-label="Should I buy navigation">
        <Link className="sib-logo" to="/" aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></Link>
        <div className="sib-nav-links"><Link to="/shop">← Back to the Shop</Link><Link to="/closet">My Closet</Link></div>
      </nav>

      <header className="sib-hero">
        <span className="sib-eyebrow">✦ SHOULD I BUY THIS? ✦</span>
        <h1>Before you buy, <em>ask DressMe.</em></h1>
        <p>We compare a piece with your style, your closet and your budget, and tell you honestly if it is worth it.</p>
      </header>

      {!productId && (
        <>
          <div className="sib-tabs" role="tablist" aria-label="How do you want to check a piece?">
            {[['link', 'Paste a link'], ['photo', 'Store photo'], ['shop', 'From the Shop']].map(([id, label]) => (
              <button key={id} type="button" role="tab" aria-selected={tab === id} className={tab === id ? 'is-active' : ''}
                      onClick={() => switchTab(id)}>{label}</button>
            ))}
          </div>

          {tab === 'link' && (
            <section className="sib-panel" role="tabpanel">
              <h2 className="sib-panel-title">A piece from any online shop</h2>
              <form className="sib-form" onSubmit={submitLink}>
                <label className="sib-grow">Link to the product page
                  <input type="text" inputMode="url" autoCapitalize="off" autoCorrect="off" autoComplete="off" spellCheck="false" value={linkUrl}
                         onChange={e => setLinkUrl(e.target.value)} placeholder="https://www.myshop.tn/products/black-dress" required />
                </label>
                {(priceMissing || showPrice) && (
                  <label>Price in TND
                    <input type="number" min="1" step="any" value={linkPrice} onChange={e => setLinkPrice(e.target.value)}
                           placeholder="e.g. 120" required={priceMissing} autoFocus={priceMissing} />
                  </label>
                )}
                <button type="submit" disabled={!linkUrl.trim() || state.loading || (priceMissing && !linkPrice)}>
                  {state.loading ? 'Reading the page…' : 'Should I buy it?'}
                </button>
              </form>
              {priceMissing && (
                <p className="sib-notice">
                  {found?.title ? <>Found <b>{found.title}</b>{found.host ? <> on {found.host}</> : null}. </> : null}
                  {state.error.message}
                </p>
              )}
              {!priceMissing && !showPrice && (
                <p className="sib-hint">
                  <button type="button" className="sib-linkbtn" onClick={() => setShowPrice(true)}>The price on the page is wrong? Enter your own.</button>
                </p>
              )}
              <p className="sib-hint">
                Open the product’s own page (the one showing its price) and paste its link. We read the title, price and picture,
                and nothing is added to your closet. Some websites block automated access: then use a photo or screenshot.
              </p>
            </section>
          )}

          {tab === 'photo' && (
            <section className="sib-panel" role="tabpanel">
              <h2 className="sib-panel-title">A photo from a store</h2>
              <form className="sib-form sib-photo-form" onSubmit={submitPhoto}>
                <label className="sib-file">Photo of the piece
                  <input type="file" accept="image/*" capture="environment" onChange={onFile} />
                </label>
                {previewUrl && <img className="sib-preview" src={previewUrl} alt="Your photo" />}
                <label>Price in the store (TND)
                  <input type="number" min="1" step="1" value={photoPrice} onChange={e => setPhotoPrice(e.target.value)} placeholder="e.g. 120" required />
                </label>
                <button type="submit" disabled={!file || !photoPrice || state.loading}>{state.loading ? 'Analysing…' : 'Should I buy it?'}</button>
              </form>
              <p className="sib-hint">Use a clear photo of one piece on its own. It is analysed to give you advice and is not added to your closet.</p>
            </section>
          )}

          {tab === 'shop' && (
            <section className="sib-panel" role="tabpanel">
              <h2 className="sib-panel-title">A piece from the Shop</h2>
              <p className="sib-panel-text">Browse the Shop and press <b>“Should I buy this?”</b> on any piece. You will get the verdict right away, with nothing to fill in.</p>
              <Link className="sib-button" to="/shop">Go to the Shop ↗</Link>
            </section>
          )}
        </>
      )}

      <div ref={resultRef}>
        {state.loading && <div className="sib-loading" role="status">✦ Comparing with your closet, your taste and your budget…</div>}
        {state.error && !priceMissing && (
          <div className="sib-error" role="alert">
            <p>{friendlyError(state.error, tab)}</p>
            {tab === 'link' && LINK_CODES.has(errorCode) && errorCode !== 'rate_limited' && (
              <button type="button" className="sib-linkbtn" onClick={() => switchTab('photo')}>Upload a photo of the piece instead</button>
            )}
          </div>
        )}
        {state.data && <Result data={state.data} previewUrl={productId || state.data.path === 'link' ? null : previewUrl} />}
        {productId && !state.loading && (
          <div className="sib-actions">
            <Link className="sib-button" to="/shop">← Back to the Shop</Link>
            <button type="button" className="sib-button sib-button-ghost" onClick={checkAnother}>Check a link or a photo</button>
          </div>
        )}
      </div>
    </main>
  );
}
