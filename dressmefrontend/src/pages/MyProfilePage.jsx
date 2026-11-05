import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, CalendarCheck, ChevronDown,
  Heart, ImageOff, LogOut, Pencil, Shirt, Sparkles,
  UserRound, Wallet, X, ShoppingBag,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { imageObjectUrl } from '../services/api';
import { listLooks, lookImagePath } from '../services/outfits';
import {
  fetchStyleProfile, fetchBudget, saveBudget, fetchBudgetHistory,
} from '../services/personalization';
import profileRoom from '../assets/appel.png';
import './MyProfilePage.css';

// A single style source: the existing personalization service backed by PostgreSQL.
const STYLE_LABELS = {
  casual: 'Casual', streetwear: 'Streetwear', classic: 'Classic',
  sporty: 'Sporty', elegant: 'Elegant', bohemian: 'Bohemian', minimalist: 'Minimalist',
};
const MONEY = value => value == null ? '—'
  : `${Number(value).toLocaleString('fr-TN', { maximumFractionDigits: 3 })} TND`;
const amount = value => Number(value) || 0;
const localToday = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};
const normalTag = value => String(value ?? '').trim().toLowerCase().replace(/[\s_-]+/g, '');
const safeArr = value => Array.isArray(value) ? value : [];
const toTags = value => Array.isArray(value) ? value : (typeof value === 'string' ? [value] : []);

/**
 * The saved look API is the SAME listLooks API used by MyLooksPage.
 * Some saved look / item schemas expose style_tags and others don't.
 * Never claim a tag match when the API has not actually returned tags.
 */
function lookStyleTags(look) {
  const raw = [
    ...toTags(look.style_tags), ...toTags(look.style_tag),
    ...toTags(look.attributes?.style_tags),
    ...toTags(look.metadata?.style_tags),
  ];
  for (const piece of safeArr(look.items)) {
    raw.push(...toTags(piece.style_tags), ...toTags(piece.style_tag));
    raw.push(...toTags(piece.attributes?.style_tags));
    raw.push(...toTags(piece.attributes_snapshot?.style_tags));
    raw.push(...toTags(piece.style_tags_snapshot));
  }
  return new Set(raw.map(normalTag).filter(Boolean));
}

function rankLooks(looks, style) {
  const target = normalTag(style);
  return looks.map((look, index) => {
    const tags = lookStyleTags(look);
    const exactStyleMatch = Boolean(target && tags.has(target));
    const wears = Math.max(0, amount(look.wear_count));
    const when = Date.parse(look.created_at || '') || 0;
    return {
      ...look,
      _styleMatch: exactStyleMatch,
      _score: (exactStyleMatch ? 100 : 0)
        + (look.is_favorite ? 16 : 0)
        + Math.min(wears, 12) * 2,
      _when: when,
      _index: index,
    };
  }).sort((a, b) => b._score - a._score || b._when - a._when || a._index - b._index);
}

/** Always renders precisely 3 frames. Duplicates a real image only when fewer
 * than three different saved images are available. No invented model photos. */
function chooseThree(validRankedLooks) {
  if (!validRankedLooks.length) return [null, null, null];
  if (validRankedLooks.length === 1) return Array(3).fill(validRankedLooks[0]);
  if (validRankedLooks.length === 2) return [validRankedLooks[1], validRankedLooks[0], validRankedLooks[0]];
  if (validRankedLooks.length === 3) return [validRankedLooks[1], validRankedLooks[0], validRankedLooks[2]];
  // Rotate between high-ranked real looks each day; keep the best match central.
  const dayNumber = Math.floor(Date.now() / 86400000);
  const pool = validRankedLooks.slice(1, 7);
  const pick = dayNumber % pool.length;
  return [pool[pick], validRankedLooks[0], pool[(pick + 1) % pool.length]];
}

function Eyebrow({ children }) {
  return <span className="dm-pf-eyebrow">✧ {children} ✧</span>;
}

function Polaroid({ look, url, index }) {
  const placeholder = !url;
  return <div className={`dm-pf-polaroid dm-pf-polaroid-${index} ${placeholder ? 'is-empty' : ''}`}>
    <div className="dm-pf-polaroid-tape" aria-hidden="true" />
    <div className="dm-pf-polaroid-img">
      {url ? <img src={url} alt={look?.name ? `Saved outfit: ${look.name}` : 'Your saved outfit'} />
        : <div className="dm-pf-placeholder"><ImageOff size={25} strokeWidth={1.3} /><span>{index === 1 ? 'Your look here ♡' : 'Coming soon ✦'}</span></div>}
    </div>
    <div className="dm-pf-polaroid-label">{url ? (look?.name || 'My look ♡') : 'Your style story ♡'}</div>
  </div>;
}

function BudgetMetrics({ budget }) {
  return <div className="dm-pf-budget-metrics">
    <div><Wallet size={17} /><span><small>MONTHLY BUDGET</small><strong>{MONEY(budget?.monthly_budget_tnd)}</strong></span></div>
    <div><ShoppingBag size={17} /><span><small>SPENT THIS MONTH</small><strong>{MONEY(budget?.spent_tnd)}</strong></span></div>
    <div><Sparkles size={17} /><span><small>REMAINING</small><strong>{MONEY(budget?.remaining_tnd)}</strong></span></div>
  </div>;
}

function BudgetChart({ history }) {
  const entries = safeArr(history);
  const ceiling = Math.max(1, ...entries.flatMap(row => [amount(row.spent_tnd), amount(row.monthly_budget_tnd)]));
  return <div className="dm-pf-chart-wrap">
    <div className="dm-pf-chart" role="img" aria-label="Budget and recorded spending for the last six months">
      {entries.length ? entries.map(entry => <div className="dm-pf-chart-col" key={entry.month}>
        <div className="dm-pf-chart-bars">
          <i title={`Budget: ${MONEY(entry.monthly_budget_tnd)}`} style={{ height: `${Math.max(0, 100 * amount(entry.monthly_budget_tnd) / ceiling)}%` }} />
          <b title={`Spent: ${MONEY(entry.spent_tnd)}`} style={{ height: `${Math.max(0, 100 * amount(entry.spent_tnd) / ceiling)}%` }} />
        </div>
        <small>{entry.month?.slice(5) || '—'}</small>
      </div>) : <div className="dm-pf-chart-empty">Your monthly story starts here ✧</div>}
    </div>
    <div className="dm-pf-chart-legend"><span><i /> Budget</span><span><i /> Spent</span></div>
  </div>;
}

export default function MyProfilePage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, signOut } = useAuth();
  const [tab, setTab] = useState('style');
  const [accountOpen, setAccountOpen] = useState(false);
  const [profile, setProfile] = useState(null);
  const [budget, setBudget] = useState(null);
  const [history, setHistory] = useState([]);
  const [looks, setLooks] = useState([]);
  const [lookPhotos, setLookPhotos] = useState({});
  const lookBlobCache = useRef(new Map());
  const photoGeneration = useRef(0);
  const fetchGeneration = useRef(0);
  const [looksLoading, setLooksLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(location.state?.quizSaved ? 'Your style has been updated ✦' : '');
  const [budgetEdit, setBudgetEdit] = useState('');
  const [month, setMonth] = useState(() => localToday().slice(0, 7));

  const userKey = user?.user_id;

  const load = useCallback(async () => {
    const request = ++fetchGeneration.current;
    const results = await Promise.allSettled([
        fetchStyleProfile(), fetchBudget(month), fetchBudgetHistory(6),
      ]);
      if (request !== fetchGeneration.current) return;
      if (results[0].status === 'fulfilled') setProfile(results[0].value);
      if (results[1].status === 'fulfilled') {
        setBudget(results[1].value);
        setBudgetEdit(results[1].value?.monthly_budget_tnd?.toString() ?? '');
      }
      if (results[2].status === 'fulfilled') setHistory(safeArr(results[2].value));
      const failed = results.find(result => result.status === 'rejected');
      if (failed) setError(failed.reason?.message || 'Unable to load your profile');
  }, [month, userKey]);

  useEffect(() => {
    void load();
    return () => { fetchGeneration.current++; };
  }, [load]);

  // MyLooksPage uses listLooks + imageObjectUrl(lookImagePath(outfit_id)).
  // Use exactly the same authenticated endpoint and revoke blobs on logout/unmount.
  useEffect(() => {
    let cancelled = false;
    setLooks([]);
    setLooksLoading(true);
    setLookPhotos({});
    const images = lookBlobCache.current;
    images.forEach(url => URL.revokeObjectURL(url));
    images.clear();
    ++photoGeneration.current;
    const loadLooks = async () => {
      try {
        const collected = [];
        // Retrieve several My Looks pages for useful style-aware ranking.
        for (let offset = 0; offset < 400; offset += 40) {
          const rows = await listLooks({ limit: 40, offset });
          if (cancelled) return;
          collected.push(...safeArr(rows));
          if (!Array.isArray(rows) || rows.length < 40) break;
        }
        if (!cancelled) setLooks(collected);
      } catch (err) {
        if (!cancelled) setError(err.message || 'Unable to load your saved looks');
      } finally {
        if (!cancelled) setLooksLoading(false);
      }
    };
    void loadLooks();
    return () => {
      cancelled = true;
      ++photoGeneration.current;
      images.forEach(url => URL.revokeObjectURL(url));
      images.clear();
    };
  }, [userKey]);

  const rankedLooks = useMemo(() => rankLooks(looks, profile?.current_style), [looks, profile?.current_style]);
  const imagesToTry = useMemo(() => rankedLooks.slice(0, 12), [rankedLooks]);
  useEffect(() => {
    if (!imagesToTry.length) return;
    let active = true;
    const generation = ++photoGeneration.current;
    const fetchImages = async () => {
      // Incrementally try the best matching saved looks, including a fallback if a snapshot is missing.
      for (const look of imagesToTry) {
        if (!active || generation !== photoGeneration.current) return;
        const id = look.outfit_id;
        if (id == null || lookBlobCache.current.has(id)) continue;
        try {
          const url = await imageObjectUrl(lookImagePath(id));
          if (!active || generation !== photoGeneration.current) {
            URL.revokeObjectURL(url);
            return;
          }
          lookBlobCache.current.set(id, url);
          setLookPhotos(previous => ({ ...previous, [id]: url }));
        } catch { /* A look can still be saved without an accessible photo. */ }
      }
    };
    void fetchImages();
    return () => { active = false; };
  }, [imagesToTry]);

  const realPhotos = useMemo(
    () => rankedLooks.filter(look => Boolean(lookPhotos[look.outfit_id])),
    [rankedLooks, lookPhotos],
  );
  const gallery = useMemo(() => chooseThree(realPhotos), [realPhotos]);
  const initials = user?.name?.trim()?.slice(0, 1)?.toUpperCase() || '♡';
  const styleName = profile?.current_style
    ? STYLE_LABELS[profile.current_style] || profile.current_style
    : 'Your story begins here';
  const shares = safeArr(profile?.observed_style_shares).slice(0, 7);

  async function changeBudget(event) {
    event.preventDefault();
    const value = Number(budgetEdit);
    if (budgetEdit === '' || !Number.isFinite(value) || value < 0) {
      setError('Enter a valid monthly budget.'); return;
    }
    setBusy(true); setError('');
    try {
      await saveBudget(value, month);
      setNotice('Monthly budget saved ♡');
      await load();
    } catch (err) { setError(err.message || 'Unable to save budget'); }
    finally { setBusy(false); }
  }

  async function logout() {
    setBusy(true);
    try { await signOut(); navigate('/login', { replace: true }); }
    catch (err) { setError(err.message || 'Unable to sign out'); }
    finally { setBusy(false); }
  }

  const monthInput = <form className="dm-pf-budget-editor" onSubmit={changeBudget}>
    <label>Month<input type="month" value={month} onChange={event => setMonth(event.target.value)} required /></label>
    <label>Set budget (TND)<input type="number" min="0" step="0.001" value={budgetEdit}
      onChange={event => setBudgetEdit(event.target.value)} placeholder="e.g. 2000" required /></label>
    <button className="dm-pf-small-yellow" type="submit" disabled={busy}>Save budget</button>
  </form>;

  const chart = <BudgetChart history={history} />;

  return <main className="dm-pf-page" style={{ '--dm-pf-wall': `url("${profileRoom}")` }}>
    <div className="dm-pf-room" aria-hidden="true" />
    <header className="dm-pf-nav">
      <button className="dm-pf-brand" type="button" onClick={() => navigate('/')}>Dress<span>Me</span><sup>✦</sup></button>
      <button className="dm-pf-nav-back" type="button" onClick={() => navigate('/closet')}><ArrowLeft size={15} /> My Closet</button>
      <div className="dm-pf-account">
        <button type="button" className="dm-pf-account-button" onClick={() => setAccountOpen(value => !value)} aria-expanded={accountOpen}>
          <span className="dm-pf-account-avatar">{initials}</span>
          <span>{user?.name || 'My account'}</span><ChevronDown size={14} />
        </button>
        {accountOpen && <div className="dm-pf-account-menu">
          <button type="button" onClick={() => setAccountOpen(false)}><UserRound size={15} /> My Profile</button>
          <button type="button" onClick={logout} disabled={busy}><LogOut size={15} /> Log out</button>
        </div>}
      </div>
    </header>

    <div className="dm-pf-content">
      <section className="dm-pf-hero">
        <div className="dm-pf-hero-title">
          <Eyebrow>PERSONAL STYLE FILE</Eyebrow>
          <h1>My <em>Profile.</em><span> ♡</span></h1>
          <p>Your style story, your rules, your budget.</p>
        </div>
        <div className="dm-pf-hero-scrap" aria-hidden="true">
          <span>Style<br />Smarter.<br />Choose Better. ♡</span>
          <div className="dm-pf-hero-note">Same closet.<br />Brighter days. ♡</div>
        </div>
      </section>
      <div className="dm-pf-tabs" role="tablist" aria-label="Profile sections">
        <button type="button" role="tab" aria-selected={tab === 'style'} className={tab === 'style' ? 'active' : ''} onClick={() => setTab('style')}><Heart size={16} /> My Style</button>
        <button type="button" role="tab" aria-selected={tab === 'budget'} className={tab === 'budget' ? 'active' : ''} onClick={() => setTab('budget')}><Wallet size={16} /> My Budget</button>
      </div>

      {tab === 'style' ? <section className="dm-pf-style-layout" aria-label="My Style">
        <article className="dm-pf-panel dm-pf-style-main">
          <Eyebrow>YOUR CURRENT STYLE</Eyebrow>
          <div className="dm-pf-style-heading">
            <div>
              <h2>{styleName}</h2>
              <p>{profile?.current_style ? (profile?.vector_status === 'ready' ? 'Based on your quiz, real wears and favorite outfits.' : 'Your current declared style. Wear-based learning is not available yet.') : 'Take the style quiz to begin your personal fashion file.'}</p>
            </div>
            <Sparkles className="dm-pf-heading-sparkle" size={30} />
          </div>
          <div className="dm-pf-style-pills">{safeArr(profile?.declared_styles).length ? safeArr(profile?.declared_styles).slice(0, 4).map(style =>
            <span key={style}>✦ {STYLE_LABELS[style] || style}</span>) : <span>✦ Your style journey</span>}</div>
          <div className="dm-pf-photo-composition">
            <span className="dm-pf-handwritten dm-pf-handwriting-left">Comfort<br />meets<br />attitude ♡</span>
            <div className="dm-pf-polaroids" aria-label="Your saved looks most relevant to your style">
              {gallery.map((look, index) => <Polaroid key={`${look?.outfit_id ?? 'empty'}-${index}`} look={look}
                url={look ? lookPhotos[look.outfit_id] : null} index={index} />)}
            </div>
            <span className="dm-pf-handwritten dm-pf-handwriting-right">My real<br />looks ♡</span>
            {looksLoading && !looks.length && <span className="dm-pf-photos-loading">Opening your lookbook…</span>}
          </div>
          <div className="dm-pf-style-actions">
            <button className="dm-pf-yellow" type="button" onClick={() => navigate('/style-quiz')}>
              <Pencil size={16} /> {profile?.quiz_completed ? 'Retake Style Quiz' : 'Start Style Quiz'} <ArrowRight size={15} />
            </button>
            {!looksLoading && realPhotos.length === 0 && <button type="button" className="dm-pf-link" onClick={() => navigate(looks.length ? '/looks' : '/mirror')}>{looks.length ? 'View saved looks' : 'Create your first look'} <ArrowRight size={14} /></button>}
          </div>
        </article>

        <article className="dm-pf-panel dm-pf-style-learns">
          <Eyebrow>LEARNING FROM YOU</Eyebrow>
          <h3>Style that grows with you.</h3>
          <p>DressMe learns from outfits you wore and looks you <Heart size={12} fill="currentColor" /> saved as favorites. Never from likes on individual clothes.</p>
          <div className="dm-pf-stats">
            <div><Shirt size={17} /><strong>{profile?.stats?.wardrobe_pieces ?? 0}</strong><small>Closet pieces</small></div>
            <div><Heart size={17} /><strong>{profile?.stats?.favorite_outfits ?? 0}</strong><small>Favorite looks</small></div>
            <div><CalendarCheck size={17} /><strong>{profile?.stats?.outfit_wear_events ?? 0}</strong><small>Outfit wears</small></div>
          </div>
          <span className="dm-pf-learning-source">{profile?.style_shares_source === 'fashion_siglip' ? 'FashionSigLIP · weighted by real outfit wears' : profile?.style_shares_source === 'style_tags_indicative' ? 'Indicative style tags · not a learned taste vector' : 'Style signals update as you save and wear looks'}</span>
        </article>

        <article className="dm-pf-panel dm-pf-style-discovery">
          <Eyebrow>STYLE DISCOVERY</Eyebrow>
          <div className="dm-pf-discovery-title"><h3>How you dress</h3><span>♡</span></div>
          {profile?.embedding_style_profile?.dominant_styles?.length > 0 && <p className="dm-pf-style-explainer">
            Main styles: {profile.embedding_style_profile.dominant_styles.map(style => STYLE_LABELS[style] || style).join(' · ')}
          </p>}
          <div className="dm-pf-bars">
            {shares.length ? shares.map(row => <div className="dm-pf-style-bar" key={row.style}>
              <span>{STYLE_LABELS[row.style] || row.style}</span>
              <div className="dm-pf-bar-track"><i style={{ width: `${Math.min(100, Math.max(0, amount(row.share) * 100))}%` }} /></div>
              <strong>{Math.round(amount(row.share) * 100)}%</strong>
            </div>) : <div className="dm-pf-no-shares">Your style distribution will appear when there is enough comparable wardrobe data.</div>}
          </div>
          {profile?.embedding_style_profile?.reliability === 'limited_sample' && <small className="dm-pf-reliability">Exploratory results · limited sample</small>}
          <button type="button" className="dm-pf-explore" onClick={() => navigate('/looks')}>Explore my looks <ArrowRight size={15} /></button>
        </article>

      </section> : <section className="dm-pf-budget-layout" aria-label="My Budget">
        {/* Future budget XAI can be added below this panel by your teammate. */}
        <article className="dm-pf-panel dm-pf-budget-glance dm-pf-budget-only">
          <div className="dm-pf-budget-glance-left">
            <Eyebrow>SMART SHOPPING FILE</Eyebrow>
            <h2>Spend with <em>intention.</em></h2>
            <BudgetMetrics budget={budget} />
            {monthInput}
            {budget?.budget_set_on && budget.budget_set_on !== month &&
              <small className="dm-pf-budget-note">Using the budget from {budget.budget_set_on} until you set a new one.</small>}
          </div>
          <div className="dm-pf-budget-glance-right">
            <Eyebrow>YOUR MONTHLY JOURNEY</Eyebrow>
            <h3>Budget vs. actual spending</h3>
            {chart}
          </div>
        </article>
      </section>}
    </div>

    {(error || notice) && <div className={`dm-pf-toast ${error ? 'is-error' : ''}`} role={error ? 'alert' : 'status'}>
      <span>{error || `✧ ${notice}`}</span>
      <button type="button" onClick={() => { if (error) { setError(''); void load(); } else setNotice(''); }} aria-label="Dismiss"><X size={16} /></button>
    </div>}

  </main>;
}
