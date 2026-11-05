import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { imageObjectUrl } from '../services/api';
import { useAuth } from '../contexts/AuthContext';
import { saveLook } from '../services/outfits';
import { planGeneratedTryOn, renderGeneratedLook } from '../services/generatedTryOn';
import { fetchWardrobe, itemDisplayPath, itemOriginalPath, itemSlot, pretty } from '../services/wardrobe';
import {
  createSession, createSessionFromLatestPhoto, loadSession, sessionImagePath, renderOutfit, renderAccessory,
  undoTryon, resetTryon, tryonConnection, deleteTryon
} from '../services/tryon';
import mirrorRoom from '../assets/mirror-room-dressme.png';
import './VirtualTryOnPage.css';

const MAIN = [
  { id: 'upper', label: 'Tops', icon: '♧' },
  { id: 'lower', label: 'Bottoms', icon: '▤' },
  { id: 'onepiece', label: 'Dresses & Jumpsuits', icon: '♢' },
];
const ACCESS = [
  { id: 'shoes', label: 'Shoes' }, { id: 'bag', label: 'Bags' },
  { id: 'hat', label: 'Hats & Caps' }, { id: 'glasses', label: 'Glasses' },
  { id: 'necklace', label: 'Necklaces' }, { id: 'earrings', label: 'Earrings' },
  { id: 'bracelet', label: 'Bracelets' }, { id: 'ring', label: 'Rings' },
  { id: 'watch', label: 'Watches' }, { id: 'scarf', label: 'Scarves' },
  { id: 'belt', label: 'Belts' },
];
const EMPTY = { upper: null, lower: null, onepiece: null };

function Piece({ item, active, onClick, disabled }) {
  // Keep the existing selection handlers: only the Polaroid thumbnail changes.
  const [imageFailed, setImageFailed] = useState(false);
  useEffect(() => setImageFailed(false), [item.thumb]);
  const name = pretty(item.category);
  return <button className={`dm-mirror-piece ${active ? 'selected' : ''}`} type="button"
    onClick={onClick} disabled={disabled} aria-pressed={active} title={name}>
    <span className="dm-mirror-piece-image">
      {item.thumb && !imageFailed
        ? <img src={item.thumb} alt={name} loading="lazy" decoding="async"
            onError={() => setImageFailed(true)} />
        : <span className="dm-mirror-piece-image-fallback" aria-label="Photo unavailable">♡</span>}
    </span>
    <strong>{name}</strong>
    <small>{item.attributes?.primary_color || 'Your style'}</small>
    {active && <span className="dm-mirror-piece-check">✓</span>}
  </button>;
}

export default function VirtualTryOnPage() {
  const navigate = useNavigate();
  const { user, signOut } = useAuth();
  const [saveOpen, setSaveOpen] = useState(false);
  const [lookName, setLookName] = useState('My Look');
  const [savedLook, setSavedLook] = useState(null);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const location = useLocation();
  const generatedRefs = location.state?.generatedOutfit?.items;
  const generatedMode = location.state?.source === 'dressme' && Array.isArray(generatedRefs) && generatedRefs.length > 0;
  const autoStarted = useRef(false);
  const [needsPhoto, setNeedsPhoto] = useState(false);
  const [generatedWarnings, setGeneratedWarnings] = useState([]);
  const personRef = useRef(null);
  const thumbnailUrls = useRef([]);
  const renderUrl = useRef('');
  const sessionRef = useRef(null);
  const [items, setItems] = useState([]);
  const [itemsError, setItemsError] = useState('');
  const [loadingItems, setLoadingItems] = useState(true);
  const [session, setSession] = useState(null);
  const [mirrorImage, setMirrorImage] = useState('');
  const [revealVersion, setRevealVersion] = useState(0);
  const [slots, setSlots] = useState(EMPTY);
  const [mainTab, setMainTab] = useState('upper');
  const [accessTab, setAccessTab] = useState('shoes');
  const [selectedAccessory, setSelectedAccessory] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [worker, setWorker] = useState(null);
  const [profileOpen, setProfileOpen] = useState(false);
  // Only the Closet -> Mirror navigation runs the brief magical doorway effect.
  const [showPortal, setShowPortal] = useState(() => Boolean(location.state?.fromCloset));

  useEffect(() => { sessionRef.current = session; }, [session]);
  useEffect(() => {
    if (!notice) return undefined;
    const timer = window.setTimeout(() => setNotice(''), 4200);
    return () => window.clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const records = await fetchWardrobe();
        const loaded = await Promise.all(records.map(async record => {
          let thumb = '';
          try {
            // Authenticated fetch: images are private and require X-Dev-User-Id.
            // Prefer the segmented display cutout; fall back to the original photo.
            try {
              thumb = await imageObjectUrl(itemDisplayPath(record.item_id));
            } catch {
              thumb = await imageObjectUrl(itemOriginalPath(record.item_id));
            }
            thumbnailUrls.current.push(thumb);
          } catch { /* Do not hide an item if neither photo is available. */ }
          return { ...record, thumb, slot: itemSlot(record) };
        }));
        if (!active) return;
        setItems(loaded);
        // DressMe M4 handoff: preselect only items verified in the authenticated user's Closet.
        const generatedRefs = location.state?.generatedOutfit?.items;
        if (Array.isArray(generatedRefs) && generatedRefs.length) {
          const owned = new Map(loaded.map(it => [String(it.item_id), it]));
          const selected = { ...EMPTY };
          let firstAccessory = null;
          for (const ref of generatedRefs) {
            const item = owned.get(String(ref?.item_id));
            if (!item?.slot) continue;
            if (item.slot === 'onepiece') {
              selected.upper = null; selected.lower = null; selected.onepiece = item.item_id;
            } else if ((item.slot === 'upper' || item.slot === 'lower') && !selected.onepiece) {
              if (!selected[item.slot]) selected[item.slot] = item.item_id;
            } else if (!firstAccessory && !['upper', 'lower', 'onepiece'].includes(item.slot)) {
              firstAccessory = item;
            }
          }
          if (Object.values(selected).some(Boolean)) {
            setSlots(selected);
            setMainTab(selected.onepiece ? 'onepiece' : selected.upper ? 'upper' : 'lower');
          }
          if (firstAccessory) {
            setAccessTab(firstAccessory.slot);
            setSelectedAccessory(firstAccessory.item_id);
          }
        }
        const requested = loaded.find(i => i.item_id === location.state?.selectedItemId);
        if (requested?.slot && ['upper', 'lower', 'onepiece'].includes(requested.slot)) {
          setSlots(p => requested.slot === 'onepiece'
            ? { ...EMPTY, onepiece: requested.item_id }
            : { ...p, onepiece: null, [requested.slot]: requested.item_id });
          setMainTab(requested.slot);
        } else if (requested?.slot) {
          setAccessTab(requested.slot);
          setSelectedAccessory(requested.item_id);
        }
      } catch (err) { if (active) setItemsError(err.message); }
      finally { if (active) setLoadingItems(false); }
    })();
    return () => {
      active = false;
      thumbnailUrls.current.forEach(URL.revokeObjectURL);
      if (renderUrl.current) URL.revokeObjectURL(renderUrl.current);
    };
  }, [location.state?.selectedItemId]);

  async function showSession(state) {
    // Fetch the private image with the user's auth header before displaying it.
    const nextUrl = await imageObjectUrl(sessionImagePath(state.session_id));
    const oldUrl = renderUrl.current;
    renderUrl.current = nextUrl;
    setMirrorImage(nextUrl);
    setSession(state);
    setSavedLook(null);
    setSaveOpen(false);
    // Re-mount the picture/particles so every successful image has its own reveal.
    setRevealVersion(i => i + 1);
    // Keep the previous blob alive briefly while the new picture fades in.
    if (oldUrl) window.setTimeout(() => URL.revokeObjectURL(oldUrl), 1800);
  }

  async function visualizeGenerated(state, plan) {
    setBusy('outfit'); setError(''); setNotice(''); setNeedsPhoto(false);
    const warnings = [...plan.warnings];
    try {
      // Always render from this user's original photo, never from the previous look.
      const result = await renderGeneratedLook(state, plan);
      warnings.splice(0, warnings.length, ...result.warnings);
      await showSession(result.session);
      setSlots(plan.slots);
      setGeneratedWarnings(warnings);
      setSelectedAccessory(null);
      setNotice(warnings.length ? 'Look généré avec certaines limites VTO.' : 'Ton look DressMe est prêt ! ♡');
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'reveal' } }));
    } catch (err) {
      // Keep the uploaded photo so Retry does not require uploading again.
      await showSession(state).catch(() => {});
      setError(`Le rendu automatique n’a pas abouti : ${err.message}`);
    } finally { setBusy(''); }
  }

  async function retryGenerated(plan) {
    if (!plan || plan.error || busy) return;
    setError(''); setBusy('photo');
    try {
      const state = sessionRef.current?.session_id ? sessionRef.current : await createSessionFromLatestPhoto();
      await visualizeGenerated(state, plan);
    } catch (err) {
      if (err.status === 404) {
        setNeedsPhoto(true);
        setNotice('Ajoute une photo plein pied : DressMe lancera automatiquement le rendu.');
      } else setError(err.message);
      setBusy('');
    }
  }

  useEffect(() => {
    if (!generatedMode || loadingItems || autoStarted.current) return;
    autoStarted.current = true; // StrictMode must not launch the same remote render twice.
    const plan = planGeneratedTryOn(items, generatedRefs);
    if (plan.error) { setError(plan.error); return; }
    const readySessionId = location.state?.renderedSessionId;
    if (readySessionId) {
      // The render was already performed while the user was in M4.
      (async () => {
        setBusy('photo');
        try {
          const ready = await loadSession(readySessionId); // validated against signed-in user
          if (!ready.steps_count) throw new Error('Le rendu enregistré est incomplet.');
          await showSession(ready);
          setSlots(plan.slots);
          setGeneratedWarnings(location.state?.renderWarnings || []);
          setNotice('Voici ton look généré par DressMe ! ♡');
        } catch (err) {
          setError(`Impossible de retrouver le rendu : ${err.message}`);
        } finally { setBusy(''); }
      })();
      return;
    }
    // No personal photo yet: ask once, then render automatically.
    retryGenerated(plan);
  }, [generatedMode, loadingItems, items, generatedRefs]);

  async function uploadPerson(e) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      setError('Choose a JPG, PNG or WebP photo.'); return;
    }
    setBusy('photo'); setError(''); setNotice('');
    try {
      const previous = sessionRef.current?.session_id;
      const state = await createSession(file, false);
      if (generatedMode) {
        const plan = planGeneratedTryOn(items, generatedRefs);
        if (plan.error) { await showSession(state); setError(plan.error); }
        else await visualizeGenerated(state, plan);
      } else {
        await showSession(state);
        setSlots({ ...EMPTY });
        setSelectedAccessory(null);
        setNotice('Your photo is in the mirror! Pick an outfit or an accessory ♡');
      }
      if (previous && previous !== state.session_id) {
        await deleteTryon(previous).catch(() => {});
      }
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  function chooseCore(slot, id) {
    setNotice('');
    setSlots(prev => prev[slot] === id
      ? { ...prev, [slot]: null }
      : slot === 'onepiece'
        ? { ...EMPTY, onepiece: id }
        : { ...prev, onepiece: null, [slot]: id });
  }

  async function generateCore() {
    if (!session?.session_id || !Object.values(slots).some(Boolean)) return;
    setBusy('outfit'); setError(''); setNotice('');
    try {
      const result = await renderOutfit(session.session_id, slots);
      await showSession(result);
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'reveal' } }));
      setSelectedAccessory(null);
      setNotice('Outfit ready! Your mirror restarted from your original photo ♡');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function addAccess() {
    const item = items.find(i => i.item_id === selectedAccessory);
    // Accessories are independent of the outfit pipeline: only the personal photo is required.
    if (!session?.session_id || !item || item.slot !== accessTab) return;
    setBusy('accessory'); setError(''); setNotice('');
    try {
      const result = await renderAccessory(session.session_id, item.item_id, accessTab);
      await showSession(result);
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'reveal' } }));
      setSelectedAccessory(null);
      setNotice(`${pretty(accessTab)} added to your look ♡`);
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function undo() {
    if (!session?.can_undo) return;
    setBusy('undo'); setError('');
    try {
      const state = await undoTryon(session.session_id);
      await showSession(state);
      setSelectedAccessory(null);
      setSlots(state.core ? { ...EMPTY, ...state.core } : { ...EMPTY });
      setNotice('Back to your previous look — no new generation needed.');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function restart() {
    if (!session) return;
    setBusy('reset'); setError('');
    try {
      const state = await resetTryon(session.session_id);
      await showSession(state);
      setSlots({ ...EMPTY }); setSelectedAccessory(null);
      setNotice('Fresh start, same photo ♡');
    } catch (err) { setError(err.message); }
    finally { setBusy(''); }
  }

  async function saveCurrentLook(event) {
    event.preventDefault();
    if (!session?.session_id || !session?.steps_count || busy) return;
    setBusy('save');setError('');
    try {
      const result = await saveLook(session.session_id, lookName, location.state?.source === 'dressme' ? 'dressme' : 'vto');
      setSavedLook(result);
      window.dispatchEvent(new CustomEvent('dressme:magic', { detail: { kind: 'save' } }));
      setSaveOpen(false);
      setNotice('Saved! Your look is now in My Looks ♡');
    } catch (err) {
      setError(err.status === 409 ? 'This exact render is already saved. Open My Looks to find it.' : err.message);
    } finally { setBusy(''); }
  }

  async function logout() {
    setLogoutBusy(true);setError('');
    try { await signOut();navigate('/login',{replace:true}); }
    catch (err) {setError(err.message);}finally {setLogoutBusy(false);}
  }

  async function checkWorker() {
    setBusy('worker'); setError('');
    try {
      const result = await tryonConnection();
      setWorker(result);
      if (!result.connected) setError('Kaggle is unavailable. Start the notebook and check the Gradio URL in FastAPI .env.');
    } catch (err) { setWorker(null); setError(err.message); }
    finally { setBusy(''); }
  }

  const mainItems = useMemo(() => items.filter(i => i.slot === mainTab), [items, mainTab]);
  const accessoryItems = useMemo(() => items.filter(i => i.slot === accessTab), [items, accessTab]);
  const hasSelection = Object.values(slots).some(Boolean);
  const working = !!busy;
  const activeAccessories = (session?.accessories || []).map(a => pretty(a.kind));
  const hasPersonalPhoto = !!session?.session_id;

  return <div className={`dm-mirror-page ${showPortal ? 'dm-from-closet' : ''}`}>
    {showPortal && <div className="dm-mirror-portal" aria-hidden="true"
      onAnimationEnd={event => { if (event.target === event.currentTarget) setShowPortal(false); }}>
      <span className="dm-mirror-portal-glow" />
      <span className="dm-mirror-portal-star star-one">✦</span>
      <span className="dm-mirror-portal-star star-two">✧</span>
      <span className="dm-mirror-portal-star star-three">✦</span>
      <span className="dm-mirror-portal-caption">your main character moment ✧</span>
    </div>}
    <div className="dm-mirror-ambient" aria-hidden="true">
      <span className="dm-mirror-whisper whisper-one">what if... ✧</span>
      <span className="dm-mirror-whisper whisper-two">main character moment ♡</span>
      <span className="dm-mirror-whisper whisper-three">a little sparkle ✦</span>
      <span className="dm-mirror-tiny-star tiny-one">✧</span>
      <span className="dm-mirror-tiny-star tiny-two">✦</span>
      <span className="dm-mirror-tiny-star tiny-three">✧</span>
    </div>
    {/* The existing photographic mirror IS the only mirror. Both image layers use the same
        1672×940 coordinates, so the photo stays aligned at every desktop aspect ratio. */}
    <svg className="dm-mirror-scene" viewBox="0 0 1672 940" preserveAspectRatio="xMinYMin meet"
      aria-hidden="true" focusable="false">
      <defs>
        <clipPath id="dm-existing-mirror-glass">
          <path d="M 276 721 L 276 177 C 276 92 365 29 485 26 C 609 26 699 94 699 177 L 699 721 Q 485 729 276 721 Z" />
        </clipPath>
        <linearGradient id="dm-mirror-subtle-reflection" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#fff2de" stopOpacity=".22"/>
          <stop offset=".34" stopColor="#fff" stopOpacity="0"/>
          <stop offset="1" stopColor="#a66d47" stopOpacity=".07"/>
        </linearGradient>
      </defs>
      <image href={mirrorRoom} width="1672" height="940" />
      {mirrorImage && <g clipPath="url(#dm-existing-mirror-glass)" key={revealVersion}>
        <image className="dm-mirror-photo-background" href={mirrorImage}
          x="276" y="25" width="423" height="699" preserveAspectRatio="xMidYMid slice" />
        <image className="dm-mirror-person-photo" href={mirrorImage}
          x="276" y="25" width="423" height="699" preserveAspectRatio="xMidYMid meet" />
        <rect x="276" y="25" width="423" height="699" fill="url(#dm-mirror-subtle-reflection)" />
        <g className="dm-mirror-sparkles">
          <text x="340" y="212">✦</text><text x="628" y="270">✧</text>
          <text x="368" y="535">✧</text><text x="589" y="602">✦</text>
        </g>
      </g>}
      {working && <g clipPath="url(#dm-existing-mirror-glass)" className="dm-mirror-working-glow">
        <rect x="276" y="25" width="423" height="699" fill="#4c292a" fillOpacity=".53" />
        <text x="482" y="355" className="dm-mirror-busy-symbol" textAnchor="middle">✦</text>
      </g>}
    </svg>
    <header className="dm-mirror-closet-navbar" aria-label="DressMe navigation">
      <button className="dm-mirror-closet-logo" type="button" onClick={() => navigate('/')}
        aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></button>
      <div className="dm-mirror-closet-navright">
        <button className="dm-mirror-closet-back" type="button" onClick={() => navigate('/')}>
          ← <span>Back home</span>
        </button>
        <div className="dm-mirror-closet-profile-wrap">
          <button className="dm-mirror-closet-profile" type="button"
            onClick={() => setProfileOpen(v => !v)} aria-expanded={profileOpen}
            aria-haspopup="menu">
            <span className="dm-mirror-closet-avatar">{user?.name?.slice(0,1)?.toUpperCase() || '♡'}</span>
            <span className="dm-mirror-profile-text">{user?.name || 'My profile'}</span><span aria-hidden="true">⌄</span>
          </button>
          {profileOpen && <div className="dm-mirror-closet-profile-menu" role="menu">
            <small className="dm-mirror-profile-email">{user?.email}</small><button type="button" role="menuitem" onClick={() => navigate('/profile')}>View profile</button>
            <button type="button" role="menuitem" onClick={() => navigate('/closet')}>My Closet</button><button type="button" role="menuitem" onClick={() => navigate('/looks')}>♡ My Looks</button><button type="button" role="menuitem" disabled={logoutBusy} onClick={logout}>Log out</button>
            <button type="button" role="menuitem" onClick={() => navigate('/')}>Back to home</button>
          </div>}
        </div>
      </div>
    </header>
    <section className="dm-mirror-tools" aria-label="Your photo and mirror controls">
      <div className="dm-mirror-tools-top">
        <button className="dm-mirror-photo-btn" type="button" onClick={() => personRef.current?.click()} disabled={working}>
          {busy === 'photo' ? '✦ Mirror magic…' : hasPersonalPhoto ? '↻ Change photo' : '✦ Upload my photo'}
        </button>
        <input ref={personRef} type="file" accept="image/jpeg,image/png,image/webp" hidden onChange={uploadPerson} />
        {!generatedMode && <div className="dm-mirror-tools-actions">
          <button type="button" onClick={undo} disabled={working || !session?.can_undo}>↶ Undo</button>
          <button type="button" onClick={restart} disabled={working || !session}>↻ Start over</button>
        </div>}
      </div>
      <p className="dm-mirror-photo-tip">Full body · Good light · Feet visible for shoes</p>
    </section>
      {generatedMode && <p className="dm-mirror-photo-tip" role="status">
        ✦ DressMe AI : ton look est automatiquement réalisé sur ta dernière photo personnelle disponible.
        {needsPhoto && ' Ajoute une photo pour démarrer sans autre action.'}
      </p>}
    <main className="dm-mirror-workspace">
      <div className="dm-mirror-workspace-heading">
        <h1>My <em>Mirror</em> <b>♡</b></h1>
        <button type="button" onClick={checkWorker} disabled={working} className={`dm-mirror-worker ${worker?.connected ? 'connected' : ''}`}
          title="Check Kaggle connection" aria-label="Check Kaggle connection">
          {worker?.connected ? '● Connected' : worker ? '○ Offline' : '◎ Connection'}
        </button>
      </div>
      {generatedMode && <section className="dm-mirror-panel dm-mirror-main-fit" aria-label="Aperçu du look DressMe">
        <div className="dm-mirror-panel-head"><h2>✦ Your DressMe AI look</h2></div>
        {busy && <p role="status">Rendu en cours sur ta photo…</p>}
        {needsPhoto && <p>Aucune photo VTO récente pour ce compte. Utilise « Upload my photo » : le rendu commencera automatiquement.</p>}
        {!busy && session?.steps_count > 0 && <p>Ton look est prêt dans le miroir ! Tu peux le sauvegarder ci-dessous dans My Looks.</p>}
        {generatedWarnings.map((w, i) => <p className="dm-mirror-photo-tip" key={i}>{w}</p>)}
        {!busy && error && <button type="button" className="dm-mirror-generate yellow"
          onClick={() => retryGenerated(planGeneratedTryOn(items,generatedRefs))}>
          ↻ Réessayer ce look
        </button>}
      </section>}
      {!generatedMode && <section className="dm-mirror-panel dm-mirror-main-fit" aria-label="Build your outfit">
        <div className="dm-mirror-panel-head">
          <h2>Build your outfit <i>✧</i></h2>
        </div>
        <div className="dm-mirror-tabbar" role="group" aria-label="Clothing slots">
          {MAIN.map(slot => <button type="button" key={slot.id} className={mainTab === slot.id ? 'active' : ''}
            onClick={() => setMainTab(slot.id)} disabled={working}>
            {slot.icon} {slot.label} {slots[slot.id] ? '✓' : ''}
          </button>)}
        </div>
        {loadingItems ? <p className="dm-mirror-inventory-empty">Loading your pieces…</p>
          : itemsError ? <p className="dm-mirror-inventory-empty" role="alert">{itemsError}</p>
          : mainItems.length ? <div className="dm-mirror-items">{mainItems.map(item =>
            <Piece key={item.item_id} item={item} active={slots[mainTab] === item.item_id}
              disabled={working} onClick={() => chooseCore(mainTab, item.item_id)}/>)}</div>
          : <p className="dm-mirror-inventory-empty">No pieces here · <button type="button" onClick={() => navigate('/closet')}>Browse Closet ↗</button></p>}
        <div className="dm-mirror-panel-bottom">
          {hasSelection && <div className="dm-mirror-active" title="Selected outfit pieces">
            {Object.entries(slots).filter(([,id]) => id).map(([slot, id]) =>
              <span key={slot}>{pretty(slot)}: {pretty(items.find(i => i.item_id === id)?.category)}</span>)}
          </div>}
          <button className="dm-mirror-generate yellow" type="button" onClick={generateCore}
            disabled={working || !hasPersonalPhoto || !hasSelection}>✦ Try On My Outfit ♡</button>
        </div>
      </section>}
      {!generatedMode && <section className="dm-mirror-panel dm-mirror-accessories" aria-label="Shoes and accessories">
        <div className="dm-mirror-panel-head">
          <h2>Accessorize it! <i>♡</i></h2>
        </div>
        <div className="dm-mirror-tabbar dm-mirror-accessory-tabs" role="group" aria-label="Accessory categories">
          {ACCESS.map(kind => <button type="button" key={kind.id} className={accessTab === kind.id ? 'active' : ''}
            onClick={() => { setAccessTab(kind.id); setSelectedAccessory(null); }} disabled={working}>{kind.label}</button>)}
        </div>
        {loadingItems ? <p className="dm-mirror-inventory-empty">Loading your pieces…</p>
          : itemsError ? <p className="dm-mirror-inventory-empty" role="alert">{itemsError}</p>
          : accessoryItems.length ? <div className="dm-mirror-items dm-mirror-accessory-items">{accessoryItems.map(item =>
            <Piece key={item.item_id} item={item} active={selectedAccessory === item.item_id}
              disabled={working} onClick={() => setSelectedAccessory(p => p === item.item_id ? null : item.item_id)}/>)}</div>
          : <p className="dm-mirror-inventory-empty">Nothing here yet · <button type="button" onClick={() => navigate('/closet')}>Browse Closet ↗</button></p>}
        <div className="dm-mirror-panel-bottom">
          {activeAccessories.length > 0 && <div className="dm-mirror-active" title="Accessories on your look">
            <span>On your look: {activeAccessories.join(' · ')}</span></div>}
          <button className="dm-mirror-generate pink" type="button" onClick={addAccess}
            disabled={working || !hasPersonalPhoto || !selectedAccessory}>♡ Add to My Look</button>
        </div>
      </section>}
      {(error || working || notice) && <div className="dm-mirror-feedback" aria-live="polite">
        {error ? <p className="dm-mirror-error" role="alert">{error}</p>
          : working ? <p role="status">{busy === 'outfit' ? 'Styling your outfit…' : busy === 'accessory' ? 'Adding the finishing touch…' : busy === 'photo' ? 'A little mirror magic…' : 'Updating your mirror…'}</p>
          : <p role="status">{notice}</p>}
      </div>}
    </main>
    <section className={`dm-mirror-save-card ${session?.steps_count ? 'is-ready' : 'is-empty'} ${savedLook ? 'is-saved' : ''}`}
      aria-label="Save your final look">
      <span className="dm-mirror-polaroid-tape" aria-hidden="true" />
      <div className="dm-mirror-polaroid-art" aria-hidden="true"><span>♡</span><i>✦</i></div>
      <div className="dm-mirror-save-card-header">
        <span>✦ MY LOOKBOOK ♡</span>
      </div>
      <h2>{savedLook ? 'Look saved!' : 'Love this look?'}</h2>
      <p>{savedLook ? 'Ready in My Looks.'
        : session?.steps_count ? 'Keep your favorite look.'
        : 'Try on, then save.'}</p>
      <button type="button" className="dm-mirror-save-featured"
        onClick={() => {
          if (savedLook) { navigate('/looks'); return; }
          setError(''); setLookName('My Look'); setSaveOpen(true);
        }}
        disabled={working || (!savedLook && !session?.steps_count)}>
        {savedLook ? '✓ View saved look ↗' : '♡ Save the Look'}
      </button>
      <button type="button" className="dm-mirror-looks-shortcut" onClick={() => navigate('/looks')}>
        Browse My Looks <span aria-hidden="true">↗</span>
      </button>
    </section>
    {saveOpen && <div className="dm-mirror-save-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!working)setSaveOpen(false)}}>
      <section className="dm-mirror-save-modal" role="dialog" aria-modal="true" aria-labelledby="dm-save-title">
        <button type="button" className="dm-mirror-modal-close" aria-label="Close" disabled={working} onClick={()=>setSaveOpen(false)}>×</button>
        <span className="dm-mirror-save-eyebrow">YOUR DIGITAL LOOKBOOK ✦</span>
        <h2 id="dm-save-title">Keep this <em>moment.</em> ♡</h2>
        <p>We'll keep this final VTO image and every piece in the look. Nothing else is saved automatically.</p>
        <form onSubmit={saveCurrentLook}>
          <label htmlFor="dm-look-name">NAME YOUR LOOK</label>
          <input id="dm-look-name" maxLength={120} required autoFocus value={lookName}
            onChange={e=>setLookName(e.target.value)} placeholder="e.g. Friday coffee date" />
          <div className="dm-mirror-save-modal-actions">
            <button type="button" onClick={()=>setSaveOpen(false)} disabled={working}>Not now</button>
            <button className="dm-mirror-confirm-save" type="submit" disabled={working || !lookName.trim()}>{busy==='save' ? 'Saving…' : '♡ Save the Look'}</button>
          </div>
        </form>
        {error && <p className="dm-mirror-save-alert" role="alert">{error}</p>}
      </section>
    </div>}
  </div>;
}
