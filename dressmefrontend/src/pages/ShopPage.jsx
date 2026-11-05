// DressMe Shop — presentation-only refresh.
// The catalog, search payload, wardrobe compatibility filter and product sources are unchanged.
import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { catalogStatus, searchProducts } from '../api/dressmeApi';
import ShopProductCards from '../components/ShopProductCards';
import boutiquePhoto from '../assets/ShopBoutiqueCher.webp';
import '../components/P5.css';
import './ShopPage.css';

const CATEGORIES = [
  ['', 'All categories'], ['TOP', 'Tops'], ['BOTTOM', 'Bottoms'], ['DRESS', 'Dresses'],
  ['OUTERWEAR', 'Jackets & layers'], ['SHOES', 'Shoes'],
];
const EXAMPLES = ['denim jacket', 'red dress', 'white sneakers', 'black bag'];
const GENDERS = [['', 'All styles'], ['Women', 'Women'], ['Men', 'Men']];

const friendlyError = error => {
  if (error?.status === 404) return 'Our shop is temporarily unavailable. Please try again later.';
  if (error?.status === 401 || error?.status === 403) return 'Please sign in again to view the shop.';
  if (error?.status === 503 || error?.code === 'BACKEND_UNREACHABLE') return 'The shop cannot connect right now. Please try again in a moment.';
  return 'We could not load your selection. Please try again.';
};

export default function ShopPage() {
  const [params, setParams] = useSearchParams();
  // Keep URLs received from Find Gaps, outfit recommendations, etc. intact.
  // On direct arrival, offer an editable, valid default query rather than an empty mandatory field.
  const [query, setQuery] = useState(() => params.get('q') || 'top');
  const [category, setCategory] = useState(() => params.get('category') || '');
  const [budget, setBudget] = useState('');
  const [gender, setGender] = useState('');
  const [usable, setUsable] = useState(false);
  const [status, setStatus] = useState(null);
  const [state, setState] = useState({ loading: false, error: null, data: null });
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [confirmed, setConfirmed] = useState(false);
  const [lastSearch, setLastSearch] = useState(null);
  const queryRef = useRef(null);
  const dialogRef = useRef(null);
  const latestRequest = useRef(0);

  useEffect(() => { catalogStatus().then(setStatus).catch(() => setStatus(null)); }, []);
  useEffect(() => {
    if (!filtersOpen) return undefined;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    queryRef.current?.focus();
    return () => { document.body.style.overflow = previousOverflow; };
  }, [filtersOpen]);

  // Same API call, same field names, same backend ranking and top_k as the original ShopPage.
  const search = async (event, text = query) => {
    event?.preventDefault();
    if (!text.trim() || state.loading) return;
    const term = text.trim();
    const snapshot = { term, category, budget, gender, usable };
    const requestId = ++latestRequest.current;
    setQuery(term);
    setLastSearch(snapshot);
    setParams(category ? { q: term, category } : { q: term }, { replace: true });
    setConfirmed(true);
    setFiltersOpen(false);
    setState({ loading: true, error: null, data: null });
    try {
      const data = await searchProducts({
        query: term, top_k: 24, only_usable_by_m4: usable,
        ...(category && { category }), ...(budget && { budget_tnd: Number(budget) }),
        ...(gender && { gender }),
      });
      if (requestId === latestRequest.current) setState({ loading: false, error: null, data });
    } catch (error) {
      if (requestId === latestRequest.current) setState({ loading: false, error, data: null });
    }
  };

  const closeFilters = () => { if (confirmed && !state.loading) setFiltersOpen(false); };
  useEffect(() => {
    if (!filtersOpen) return undefined;
    const handler = e => {
      if (e.key === 'Escape' && confirmed) closeFilters();
      if (e.key === 'Tab' && dialogRef.current) {
        const controls = Array.from(dialogRef.current.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href]'));
        if (!controls.length) return;
        const first = controls[0], last = controls[controls.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [filtersOpen, confirmed, state.loading]);

  const results = state.data;
  const shownCount = results?.candidates?.length || 0;
  const genderName = GENDERS.find(([value]) => value === lastSearch?.gender)?.[1] || 'All styles';
  const categoryName = CATEGORIES.find(([value]) => value === lastSearch?.category)?.[1] || 'All categories';

  return (
    <main className="p5-shop dm-shop-page" style={{ '--dm-shop-photo': `url("${boutiquePhoto}")` }}>
      <nav className="p5-shop-nav dm-shop-nav" aria-label="Shop navigation">
        <Link className="dm-closet-logo p5-logo" to="/" aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></Link>
        <Link className="dm-shop-back" to="/closet">← My Closet</Link>
      </nav>

      <header className="dm-shop-hero">
        <div className="dm-shop-hero-copy">
          <span className="dm-shop-eyebrow">✦ DRESSME SHOPPING EDIT ✦</span>
          <h1>Find your next <em>favorite piece.</em></h1>
          <p>Real pieces from local shops. Your style, your budget, your choice.</p>
          {status && (
            <div className="dm-shop-status">
              {status.loaded ? <span>✧ {status.n_available} items available in our catalog</span> : <span>Catalog currently unavailable</span>}
              {status.is_mock && <span className="dm-shop-demo">Demo catalog</span>}
            </div>
          )}
        </div>
        <div className="dm-shop-hero-photo" aria-hidden="true" />
      </header>

      {confirmed && (
        <section className="dm-shop-filter-bar" aria-label="Current search and filters">
          <div className="dm-shop-current-search">
            <span className="dm-shop-current-label">YOUR SHOPPING LIST</span>
            <strong>“{lastSearch?.term}”</strong>
          </div>
          <div className="dm-shop-active-tags" aria-label="Active filters">
            <span>{genderName}</span><span>{categoryName}</span>
            <span>{lastSearch?.budget ? `Under ${lastSearch.budget} TND` : 'No budget limit'}</span>
            {lastSearch?.usable && <span>Outfit-ready</span>}
          </div>
          <button className="dm-shop-edit" type="button" onClick={() => setFiltersOpen(true)}>✎ Edit search & filters</button>
        </section>
      )}

      <section className="dm-shop-results" aria-live="polite" aria-label="Shop products">
        <div className="dm-shop-results-heading">
          <div>
            <span className="dm-shop-eyebrow">✧ SELECTED FOR YOUR SEARCH ✧</span>
            <h2>{state.loading ? 'Finding your pieces…' : results ? 'The shopping edit' : 'The boutique awaits you'}</h2>
            <p>{state.loading ? 'Matching real items to your choices.' : results ? `${results.n_after_filters} matches found · Showing ${shownCount} matching pieces` : 'Tell us what you are looking for to discover your edit.'}</p>
          </div>
          {confirmed && <span className="dm-shop-edit-note">♡ Shopping smarter starts here</span>}
        </div>

        {state.loading && <div className="dm-shop-loading" role="status" aria-label="Loading products">
          {Array.from({ length: 8 }, (_, i) => <div key={i} className="dm-shop-skeleton"><div/><span/><span/></div>)}
        </div>}

        {!state.loading && state.error && (
          <div className="dm-shop-empty" role="alert"><span>♡</span><h3>Oops, the shop hit a little snag.</h3><p>{friendlyError(state.error)}</p>
            <button type="button" onClick={() => setFiltersOpen(true)}>Edit my search</button></div>
        )}

        {!state.loading && results && (
          <>
            {(results.warnings || []).some(w => w.code === 'CATALOG_MOCK') &&
              <p className="dm-shop-advisory">Some sample catalog entries may not reflect real prices or stock.</p>}
            {shownCount ? (
              <>
                <div className="dm-shop-product-grid"><ShopProductCards products={results.candidates} /></div>
                {results.n_after_filters > shownCount && <p className="dm-shop-more-note">
                  Showing the {shownCount} top matches returned by the catalog. Refine your search to discover more.
                  <button type="button" onClick={() => setFiltersOpen(true)}>Refine search ↗</button>
                </p>}
              </>
            ) : <div className="dm-shop-empty"><span>✧</span><h3>Nothing in this edit — yet.</h3><p>Try another item, category or budget.</p>
                <button type="button" onClick={() => setFiltersOpen(true)}>Change my search</button></div>}
          </>
        )}
      </section>

      {filtersOpen && (
        <div className="dm-shop-dialog-backdrop" role="presentation">
          <section ref={dialogRef} className="dm-shop-dialog" role="dialog" aria-modal="true" aria-label="Set up your shopping search">
            <div className="dm-shop-dialog-fields">
              <span className="dm-shop-eyebrow">✦ YOUR SHOPPING PROFILE ✦</span>
              <h2>{confirmed ? <>Change the <em>shopping edit.</em></> : <>Let’s find your <em>perfect pieces.</em></>}</h2>
              <p className="dm-shop-intro">Make these choices yours, or keep the suggested ones. You can change them anytime.</p>
              <form onSubmit={search} className="dm-shop-dialog-form">
                <fieldset className="dm-shop-genders">
                  <legend>I'm shopping for</legend>
                  <div className="dm-shop-gender-options" role="group" aria-label="Clothing section">
                    {GENDERS.map(([value, label]) => <button key={label} type="button" onClick={() => setGender(value)}
                      aria-pressed={gender === value} className={gender === value ? 'is-active' : ''}>{label}</button>)}
                  </div>
                </fieldset>
                <label className="dm-shop-field dm-shop-query-label">What are you looking for?
                  <input ref={queryRef} type="search" value={query} onChange={e => setQuery(e.target.value)} maxLength={300} required
                    placeholder="e.g. white sneakers, denim jacket…" autoComplete="off" />
                </label>
                <div className="dm-shop-dialog-row">
                  <label className="dm-shop-field">Category
                    <select value={category} onChange={e => setCategory(e.target.value)}>
                      {CATEGORIES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  <label className="dm-shop-field">Max budget (TND)
                    <input type="number" value={budget} onChange={e => setBudget(e.target.value)} min="1" step="1" placeholder="No limit" />
                  </label>
                </div>
                <label className="dm-shop-usable"><input type="checkbox" checked={usable} onChange={e => setUsable(e.target.checked)} /> Only show pieces that work in outfits</label>
                <div className="dm-shop-suggestions"><span>TRY SEARCHING</span><div>
                  {EXAMPLES.map(term => <button type="button" key={term} onClick={() => setQuery(term)}>{term}</button>)}
                </div></div>
                <div className="dm-shop-dialog-actions">
                  {confirmed && <button className="dm-shop-cancel" type="button" onClick={closeFilters}>Keep current results</button>}
                  <button className="dm-shop-confirm" type="submit" disabled={!query.trim() || state.loading}>
                    {state.loading ? 'Finding your pieces…' : confirmed ? 'Update my results ✦' : 'Show my pieces ✦'}
                  </button>
                </div>
              </form>
            </div>
            <div className="dm-shop-dialog-visual" aria-hidden="true">
              <span className="dm-shop-photo-note">Your personal boutique ♡</span>
            </div>
          </section>
        </div>
      )}
    </main>
  );
}
