import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, CalendarCheck, Check, ChevronDown, ChevronLeft,
  ChevronRight, Heart, ImageOff, LogOut, Search, Shirt, Sparkles,
  Trash2, Undo2, UserRound, X,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { imageObjectUrl } from '../services/api';
import { itemDisplayPath } from '../services/wardrobe';
import {
  deleteLook, listLooks, listLookWears, lookImagePath,
  recordLookWear, setLookFavorite, undoLookWear,
} from '../services/outfits';
import myLooksRoom from '../assets/DressMe_MyLooks_background_clean.png';
import './MyLooksPage.css';

const PER_PAGE = 40;
const SLOT_LABELS = {
  upper: 'Top', lower: 'Bottom', onepiece: 'Dress / One-piece', shoes: 'Shoes',
  bag: 'Bag', hat: 'Hat', glasses: 'Glasses', necklace: 'Necklace',
  earrings: 'Earrings', bracelet: 'Bracelet', ring: 'Ring', watch: 'Watch',
  scarf: 'Scarf', belt: 'Belt',
};
const FILTERS = [
  ['all', 'All looks'], ['favorites', '♡ Favorites'], ['worn', 'Worn'],
  ['vto', 'My Mirror'], ['dressme', 'DressMe AI'],
];
const pretty = value => String(value || 'Fashion piece').replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase());
const dateText = value => value ? new Date(value).toLocaleDateString('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric',
}) : '—';
const number = value => Number(value) || 0;

function Portrait({ look, image, eager = false }) {
  return image ? <img src={image} alt={`Saved try-on: ${look.name}`} loading={eager ? 'eager' : 'lazy'} decoding="async" />
    : <div className="dm-rw-photo-missing"><ImageOff size={27} /><span>Photo unavailable</span></div>;
}

export default function MyLooksPage() {
  const navigate = useNavigate();
  const { user, signOut } = useAuth();
  const lookUrlCache = useRef(new Map());
  const itemUrlCache = useRef(new Map());
  const loadVersion = useRef(0);
  const galleryTouchX = useRef(null);
  const [looks, setLooks] = useState([]);
  const [photos, setPhotos] = useState({});
  const [itemPhotos, setItemPhotos] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [more, setMore] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState('');
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [wears, setWears] = useState([]);
  const [wearsLoading, setWearsLoading] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [diaryOpen, setDiaryOpen] = useState(false);

  const fetchLooks = useCallback(async (offset = 0) => {
    const first = offset === 0;
    const version = ++loadVersion.current;
    if (first) setLoading(true); else setLoadingMore(true);
    setError('');
    try {
      const rows = await listLooks({ limit: PER_PAGE, offset });
      if (version !== loadVersion.current) return;
      setLooks(old => first ? rows : [...old, ...rows]);
      setMore(rows.length === PER_PAGE);
      await Promise.all(rows.map(async look => {
        const id = look.outfit_id;
        if (lookUrlCache.current.has(id)) return;
        try {
          const url = await imageObjectUrl(lookImagePath(id));
          if (version !== loadVersion.current) { URL.revokeObjectURL(url); return; }
          lookUrlCache.current.set(id, url);
          setPhotos(old => ({ ...old, [id]: url }));
        } catch { /* A lost image must not hide the saved outfit. */ }
      }));
    } catch (err) {
      if (version === loadVersion.current) setError(err.message || 'Could not open your lookbook.');
    } finally {
      if (version === loadVersion.current) { setLoading(false); setLoadingMore(false); }
    }
  }, []);

  useEffect(() => {
    fetchLooks();
    const loadedLooks = lookUrlCache.current;
    const loadedItems = itemUrlCache.current;
    return () => {
      loadVersion.current++;
      loadedLooks.forEach(url => URL.revokeObjectURL(url));
      loadedItems.forEach(url => URL.revokeObjectURL(url));
      loadedLooks.clear(); loadedItems.clear();
    };
  }, [fetchLooks, user?.user_id]);

  const visible = useMemo(() => looks.filter(look => {
    const rightFilter = filter === 'all' || (filter === 'favorites' && look.is_favorite) ||
      (filter === 'worn' && number(look.wear_count) > 0) || filter === look.source;
    const value = search.trim().toLowerCase();
    const found = !value || String(look.name || '').toLowerCase().includes(value) ||
      look.items?.some(part => `${part.category_snapshot} ${part.slot}`.toLowerCase().includes(value));
    return rightFilter && found;
  }), [looks, filter, search]);

  const activeIndex = Math.max(0, visible.findIndex(x => x.outfit_id === selectedId));
  const activeLook = visible[activeIndex] || null;
  const favoriteCount = looks.filter(x => x.is_favorite).length;
  const wornCount = looks.filter(x => number(x.wear_count) > 0).length;
  const offsets = visible.length >= 5 ? [-2, -1, 0, 1, 2]
    : visible.length >= 3 ? [-1, 0, 1]
      : visible.length === 2 ? [0, 1] : [0];
  const cards = offsets.map(offset => ({
    offset,
    look: visible[(activeIndex + offset + visible.length) % visible.length],
  })).filter(card => !!card.look);

  // Photos of the ACTUAL wardrobe pieces, using the same authenticated blob
  // approach as My Closet. Deleted wardrobe pieces retain their text snapshot.
  useEffect(() => {
    if (!detailsOpen || !activeLook) return;
    let cancelled = false;
    const requested = [...new Set((activeLook.items || []).map(x => x.wardrobe_item_id).filter(Boolean))];
    requested.forEach(async id => {
      if (itemUrlCache.current.has(id)) return;
      try {
        const url = await imageObjectUrl(itemDisplayPath(id));
        if (cancelled) { URL.revokeObjectURL(url); return; }
        itemUrlCache.current.set(id, url);
        setItemPhotos(old => ({ ...old, [id]: url }));
      } catch { /* Show original saved category when the piece is unavailable. */ }
    });
    return () => { cancelled = true; };
  }, [activeLook, detailsOpen]);

  useEffect(() => {
    if (!detailsOpen || !activeLook) { setWears([]); return; }
    let mounted = true;
    setWearsLoading(true);
    listLookWears(activeLook.outfit_id).then(rows => {
      if (mounted) setWears(rows);
    }).catch(err => {
      if (mounted) setError(err.message || 'Unable to read wear diary.');
    }).finally(() => { if (mounted) setWearsLoading(false); });
    return () => { mounted = false; };
  }, [activeLook?.outfit_id, detailsOpen]);

  function changeLook(delta) {
    if (visible.length < 2) return;
    const next = (activeIndex + delta + visible.length) % visible.length;
    window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'polaroid' } }));
    setSelectedId(visible[next].outfit_id);
    setDiaryOpen(false);
  }

  function openLook(look) {
    if (look.outfit_id !== activeLook?.outfit_id) {
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'polaroid' } }));
    }
    setSelectedId(look.outfit_id);
    setDetailsOpen(true);
    setDiaryOpen(false);
  }

  async function toggleFavorite(look) {
    if (busy) return;
    setBusy('favorite'); setError('');
    try {
      const updated = await setLookFavorite(look.outfit_id, !look.is_favorite);
      if (updated.is_favorite) window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'win' } }));
      setLooks(old => old.map(x => x.outfit_id === look.outfit_id ? updated : x));
      setNotice(updated.is_favorite ? 'Added to your favorites ♡' : 'Removed from favorites');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function markWorn(look) {
    if (busy) return;
    setBusy('wear'); setError('');
    try {
      const event = await recordLookWear(look.outfit_id);
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'wear' } }));
      setLooks(old => old.map(x => x.outfit_id === look.outfit_id
        ? { ...x, wear_count: number(x.wear_count) + 1 } : x));
      if (detailsOpen && activeLook?.outfit_id === look.outfit_id) setWears(old => [event, ...old]);
      setNotice('Added to your wear diary.');
      setDiaryOpen(true);
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function undoWear(look, wearId) {
    if (busy) return;
    setBusy('undo'); setError('');
    try {
      await undoLookWear(look.outfit_id, wearId);
      setWears(old => old.filter(x => x.wear_id !== wearId));
      setLooks(old => old.map(x => x.outfit_id === look.outfit_id
        ? { ...x, wear_count: Math.max(0, number(x.wear_count) - 1) } : x));
      setNotice('Wear entry removed.');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function deleteSaved(look) {
    if (busy || !window.confirm(`Delete “${look.name}” and its saved photo? This cannot be undone.`)) return;
    setBusy('delete'); setError('');
    try {
      await deleteLook(look.outfit_id);
      setLooks(old => old.filter(x => x.outfit_id !== look.outfit_id));
      setDetailsOpen(false);
      setSelectedId(null);
      const url = lookUrlCache.current.get(look.outfit_id);
      if (url) URL.revokeObjectURL(url);
      lookUrlCache.current.delete(look.outfit_id);
      setPhotos(old => { const copy = { ...old }; delete copy[look.outfit_id]; return copy; });
      setNotice('Look removed from your saved collection.');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function logout() {
    if (busy) return;
    setBusy('logout');
    try { await signOut(); navigate('/login', { replace: true }); }
    catch (err) { setError(err.message); setBusy(''); }
  }

  return <main className="dm-rw-page" style={{ '--dm-rw-room': `url(${myLooksRoom})` }}>
    <div className="dm-rw-room" aria-hidden="true" />
    <div className="dm-rw-scene-lights" aria-hidden="true"><i/><i/><i/></div>
    <header className="dm-rw-navbar">
      <button className="dm-rw-logo" type="button" onClick={() => navigate('/')}>Dress<span>Me</span><sup>✦</sup></button>
      <nav className="dm-rw-nav-links" aria-label="Main navigation">
        <button type="button" onClick={() => navigate('/closet')}>My Closet</button>
        <button type="button" onClick={() => navigate('/mirror')}>My Mirror</button>
        <button type="button" className="dm-rw-nav-active" aria-current="page">My Looks ♡</button>
      </nav>
      <div className="dm-rw-user-zone">
        <button className="dm-rw-user-button" type="button" onClick={() => setAccountOpen(x => !x)} aria-expanded={accountOpen}>
          <span className="dm-rw-avatar">{user?.name?.charAt(0).toUpperCase() || '♡'}</span>
          {user?.name || 'My account'} <ChevronDown size={14}/>
        </button>
        {accountOpen && <div className="dm-rw-account-dropdown">
          <button type="button" onClick={() => { navigate('/profile'); setAccountOpen(false); }}><UserRound size={15}/> My Profile</button>
          <button type="button" disabled={!!busy} onClick={logout}><LogOut size={15}/> Log out</button>
        </div>}
      </div>
    </header>

    <div className="dm-rw-content">
      <div className="dm-rw-intro-row">
        <div className="dm-rw-filter-buttons" role="group" aria-label="Lookbook filters">
          {FILTERS.map(([key, label]) => <button key={key} type="button" aria-pressed={filter === key}
            className={filter === key ? 'dm-rw-filter-active' : ''} onClick={() => { setFilter(key); setDetailsOpen(false); }}>{label}</button>)}
        </div>
        <div className="dm-rw-intro">
          <span className="dm-rw-eyebrow">✦ YOUR PERSONAL LOOKBOOK ✦</span>
          <h1>My <em>Looks.</em><span className="dm-rw-title-heart">♡</span></h1>
          <p>Good outfits deserve an encore.<br/>Only the looks you choose to save live here.</p>
          <button className="dm-rw-create" type="button" onClick={() => navigate('/mirror')}>
            <Sparkles size={17}/> Create another look <ArrowRight size={16}/>
          </button>
        </div>
        <div className="dm-rw-stats" aria-label="Your lookbook statistics">
          <div className="dm-rw-stat"><span className="dm-rw-stat-doodle">✧</span><strong>{looks.length}{more ? '+' : ''}</strong><small>Saved looks</small></div>
          <div className="dm-rw-stat"><Heart className="dm-rw-stat-doodle" size={20}/><strong>{favoriteCount}</strong><small>Favorites</small></div>
          <div className="dm-rw-stat"><CalendarCheck className="dm-rw-stat-doodle" size={20}/><strong>{wornCount}</strong><small>Looks worn</small></div>
        </div>
      </div>

      <div className="dm-rw-filters">
        <label className="dm-rw-search"><Search size={16}/><span className="dm-rw-sr-only">Search looks</span>
          <input value={search} onChange={e => {setSearch(e.target.value);setDetailsOpen(false);}} placeholder="Find a look…"/></label>
      </div>

      {error && <div className="dm-rw-message dm-rw-error" role="alert">{error}<button type="button" onClick={() => {setError('');fetchLooks();}}>Retry ↻</button></div>}
      {notice && <div className="dm-rw-message dm-rw-notice" role="status"><span>✧ {notice}</span><button type="button" aria-label="Dismiss" onClick={() => setNotice('')}><X size={15}/></button></div>}

      {loading ? <div className="dm-rw-empty" role="status"><span className="dm-rw-loading-star">✦</span><h2>Opening your lookbook…</h2></div>
        : visible.length ? <>
          <section className="dm-rw-gallery" tabIndex={0} aria-label="Your saved looks carousel"
            onTouchStart={e => { galleryTouchX.current = e.changedTouches[0]?.screenX ?? null; }}
            onTouchEnd={e => { const next = e.changedTouches[0]?.screenX; if (galleryTouchX.current != null && next != null && Math.abs(next - galleryTouchX.current) > 45) changeLook(next < galleryTouchX.current ? 1 : -1); galleryTouchX.current = null; }}
            onKeyDown={e => {
            if (e.target instanceof HTMLInputElement) return;
            if (e.key === 'ArrowLeft') {e.preventDefault();changeLook(-1);}
            if (e.key === 'ArrowRight') {e.preventDefault();changeLook(1);}
          }}>
            <div className="dm-rw-gallery-halo" aria-hidden="true"/>
            <button className="dm-rw-arrow dm-rw-prev" type="button" onClick={() => changeLook(-1)} disabled={visible.length < 2} aria-label="Previous outfit"><ChevronLeft size={29}/></button>
            <div className="dm-rw-gallery-track">
              {cards.map(({look, offset}) => <article
                key={look.outfit_id} className={`dm-rw-polaroid ${offset === 0 ? 'dm-rw-center' : 'dm-rw-neighbor'}`}
                data-offset={offset} style={{ '--offset': offset }}>
                <button type="button" className="dm-rw-photo-button" onClick={() => openLook(look)}
                  aria-label={`View pieces of ${look.name}`}>
                  <div className="dm-rw-polaroid-photo"><Portrait look={look} image={photos[look.outfit_id]} eager={offset === 0}/></div>
                  <div className="dm-rw-polaroid-footer"><span>{offset === 0 ? look.name : '♡ ' + look.name}</span>
                    {offset === 0 && <span className="dm-rw-tap">View pieces ↗</span>}</div>
                </button>
                <button className={`dm-rw-heart ${look.is_favorite ? 'dm-rw-liked' : ''}`} type="button" disabled={!!busy}
                  onClick={() => toggleFavorite(look)} aria-label={look.is_favorite ? `Remove ${look.name} from favorites` : `Add ${look.name} to favorites`}
                  aria-pressed={look.is_favorite}><Heart size={18} fill={look.is_favorite ? 'currentColor' : 'none'} /></button>
                {offset === 0 && <div className="dm-rw-spotlight-stars" aria-hidden="true"><span>✧</span><span>✦</span><span>✧</span><span>✳</span></div>}
              </article>)}
            </div>
            <button className="dm-rw-arrow dm-rw-next" type="button" onClick={() => changeLook(1)} disabled={visible.length < 2} aria-label="Next outfit"><ChevronRight size={29}/></button>
          </section>
          <div className="dm-rw-carousel-bottom">
            <span className="dm-rw-slide-caption">✧ {activeLook?.source === 'dressme' ? 'DressMe AI' : 'My Mirror'} · Saved {dateText(activeLook?.created_at)}</span>
            <div className="dm-rw-dots" aria-label="Carousel pages">{visible.slice(0, 12).map(look =>
              <button type="button" key={look.outfit_id} aria-label={`Go to ${look.name}`} aria-current={look.outfit_id === activeLook?.outfit_id ? 'true' : undefined}
                className={look.outfit_id === activeLook?.outfit_id ? 'active' : ''}
                onClick={() => {
                  if (look.outfit_id !== activeLook?.outfit_id) {
                    window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'polaroid' } }));
                  }
                  setSelectedId(look.outfit_id);setDetailsOpen(false);
                }} />)}</div>
            <span className="dm-rw-position">{activeIndex + 1} / {visible.length}
              {more && <button type="button" className="dm-rw-more-inline" disabled={loadingMore} onClick={() => fetchLooks(looks.length)}>{loadingMore ? 'Loading…' : '+ More'}</button>}
            </span>
          </div>

          {activeLook && (!detailsOpen ? <section className="dm-rw-reveal-note" aria-label="Discover this outfit">
            <div className="dm-rw-reveal-scrap" aria-hidden="true">♡ <span>MY LOOKBOOK</span></div>
            <div className="dm-rw-reveal-copy"><span className="dm-rw-detail-eyebrow">✦ THE LOOK BEHIND THE PHOTO</span><h2>Every look has a story.</h2>
              <p>Click the highlighted Polaroid to see the pieces, your favorites and your wear diary.</p></div>
            <button type="button" onClick={() => openLook(activeLook)}>Explore this look <ArrowRight size={16}/></button>
          </section> : <section key={activeLook.outfit_id} className="dm-rw-details" aria-label={`Outfit details for ${activeLook.name}`}>
            <div className="dm-rw-details-intro">
              <span className="dm-rw-detail-eyebrow">✦ SAVED {dateText(activeLook.created_at).toUpperCase()}</span>
              <h2>{activeLook.name} <span>♡</span></h2>
              <p>{activeLook.source === 'dressme' ? 'A little DressMe magic, saved just for you.' : 'Styled by you, saved from your mirror.'}</p>
              <div className="dm-rw-detail-summary"><span><Shirt size={15}/>{activeLook.items?.length || 0} pieces</span><span><CalendarCheck size={15}/>Worn {number(activeLook.wear_count)} {number(activeLook.wear_count) === 1 ? 'time' : 'times'}</span></div>
              <div className="dm-rw-detail-actions">
                <button className="dm-rw-wear-main" type="button" disabled={!!busy} onClick={() => markWorn(activeLook)}><CalendarCheck size={17}/> I wore this <ArrowRight size={15}/></button>
                <button className="dm-rw-favorite-action" type="button" disabled={!!busy} onClick={() => toggleFavorite(activeLook)}>
                  <Heart size={17} fill={activeLook.is_favorite ? 'currentColor' : 'none'}/>{activeLook.is_favorite ? 'Favorited' : 'Favorite'}</button>
              </div>
              <button className="dm-rw-diary-toggle" type="button" onClick={() => setDiaryOpen(x => !x)} aria-expanded={diaryOpen}>
                {diaryOpen ? 'Hide wear diary' : 'View wear diary'} <ChevronDown size={14}/>
              </button>
            </div>
            <div className="dm-rw-breakdown">
              <div className="dm-rw-breakdown-heading"><span>✦ LOOK BREAKDOWN</span><small>The pieces from your closet</small></div>
              {activeLook.items?.length ? <div className="dm-rw-pieces">
                {activeLook.items.map((piece, i) => <div className="dm-rw-piece" key={`${piece.slot}-${piece.item_id || i}`}>
                  <div className="dm-rw-piece-visual">
                    {piece.wardrobe_item_id && itemPhotos[piece.wardrobe_item_id]
                      ? <img src={itemPhotos[piece.wardrobe_item_id]} alt={pretty(piece.category_snapshot)} loading="lazy"/>
                      : <Shirt size={32} strokeWidth={1.3} aria-label="Clothing photo unavailable"/>}
                  </div>
                  <span>{SLOT_LABELS[piece.slot] || pretty(piece.slot)}</span>
                  <strong>{pretty(piece.category_snapshot)}</strong>
                  {!piece.wardrobe_item_id && <small>Removed from closet</small>}
                </div>)}
              </div> : <p className="dm-rw-no-pieces">The saved composition is not available.</p>}
            </div>
            <div className="dm-rw-details-aside">
              <div className="dm-rw-aside-script">Your style,<br/>your story ♡</div>
              <span className="dm-rw-detail-eyebrow">✦ FROM</span>
              <span className="dm-rw-source-tag">{activeLook.source === 'dressme' ? 'DressMe AI' : 'My Mirror'}</span>
              <span className="dm-rw-detail-eyebrow">✦ SAVED ON</span>
              <span className="dm-rw-aside-date">{dateText(activeLook.created_at)}</span>
              <button type="button" className="dm-rw-delete" disabled={!!busy} onClick={() => deleteSaved(activeLook)}><Trash2 size={14}/> Delete saved look</button>
            </div>
            {diaryOpen && <div className="dm-rw-diary">
              <div className="dm-rw-diary-head"><h3>Wear diary</h3><button type="button" onClick={() => setDiaryOpen(false)} aria-label="Close wear diary"><X size={17}/></button></div>
              {wearsLoading ? <p>Loading your wear dates…</p> : wears.length ?
                <ul>{wears.map(entry => <li key={entry.wear_id}><span><Check size={15}/>{dateText(entry.worn_at)}</span>
                  <button type="button" disabled={!!busy} onClick={() => undoWear(activeLook, entry.wear_id)}><Undo2 size={15}/> Undo</button></li>)}</ul>
                : <p>No wears recorded yet. Click “I wore this” whenever you wear this outfit.</p>}
            </div>}
          </section>)}
        </> : <div className="dm-rw-empty">
          <span>♡</span><h2>{looks.length ? 'No looks match your search.' : 'Your lookbook is waiting.'}</h2>
          <p>{looks.length ? 'Try a different filter, or view all your saved looks.' : 'Create your first look in My Mirror. Only the outfits you choose to save appear here.'}</p>
          <button type="button" onClick={() => looks.length ? (setFilter('all'),setSearch('')) : navigate('/mirror')}>{looks.length ? 'Show all looks' : 'Open My Mirror'} <ArrowRight size={16}/></button>
        </div>}
    </div>
    {profileOpen && <div className="dm-rw-profile-overlay" role="presentation" onMouseDown={e => {if(e.target === e.currentTarget) setProfileOpen(false);}}>
      <section className="dm-rw-profile-card" role="dialog" aria-modal="true" aria-label="My Profile">
        <button type="button" className="dm-rw-profile-close" onClick={() => setProfileOpen(false)} aria-label="Close profile"><X size={18}/></button>
        <span className="dm-rw-profile-avatar">{user?.name?.charAt(0).toUpperCase() || '♡'}</span>
        <span className="dm-rw-eyebrow">✦ YOUR DRESSME ACCOUNT ✦</span><h2>My Profile</h2>
        <p>{user?.name || 'DressMe member'}</p><small>{user?.email || '—'}</small>
        <button type="button" onClick={() => setProfileOpen(false)}><ArrowLeft size={15}/> Back to My Looks</button>
      </section>
    </div>}
  </main>;
}
