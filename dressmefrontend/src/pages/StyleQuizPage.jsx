import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, Check, Heart, Palette, Play,
  Shirt, Sparkles, Volume2, VolumeX, WandSparkles, Wallet,
} from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import { fetchQuiz, fetchQuizDefinition, saveQuiz } from '../services/personalization';
import quizRoom from '../assets/Chambre dorée style et rêverie.png';
import './StyleQuizPage.css';

/* DressMe quiz: visual changes only. Backend field IDs, option keys, answer structure,
   conflict rules and fetch/save contracts remain exactly the same. */
const EMPTY = {
  quiz_version: 'quiz-v1', favorite_styles: [], disliked_styles: [],
  liked_colors: [], avoided_colors: [], never_worn: [],
  occasion_frequency: {}, monthly_budget_tnd: null,
};

// The backend currently serves French question text. Translate only its presentation:
// NEVER translate option.key or current.field, which PostgreSQL needs unchanged.
const QUESTIONS_EN = {
  favorite_styles: {
    title: 'Which styles feel most like you?',
    help: 'Pick up to 3 styles in order. Your first choice is your closest match.',
    label: 'YOUR STYLE, YOUR RULES',
  },
  disliked_styles: {
    title: 'Which styles are just not your vibe?',
    help: 'Optional · choose up to 2 styles you would rather avoid.',
    label: 'NOT YOUR THING?',
  },
  liked_colors: {
    title: 'Which colors do you love wearing?',
    help: 'Build your dream palette. Choose up to 5 colors.',
    label: 'YOUR COLOR CRUSH',
  },
  avoided_colors: {
    title: 'Which colors are a no for you?',
    help: 'Optional · tell us which colors to keep out of your outfits.',
    label: 'THE NO-GO PALETTE',
  },
  never_worn: {
    title: 'What would you never wear?',
    help: 'Choose the pieces that do not belong in your style story.',
    label: 'YOUR FASHION BOUNDARIES',
  },
  occasion_frequency: {
    title: 'What does your week look like?',
    help: 'Tell us how often you dress for each occasion.',
    label: 'A WEEK IN YOUR LIFE',
  },
  monthly_budget_tnd: {
    title: 'What is your monthly fashion budget?',
    help: 'Set an amount that feels comfortable. You can change it later.',
    label: 'SHOP SMARTER',
  },
};

const ENGLISH = {
  decontracte: 'Casual', casual: 'Casual', streetwear: 'Streetwear',
  classique: 'Classic', classic: 'Classic', sportif: 'Sporty', sporty: 'Sporty',
  elegant: 'Elegant', elegante: 'Elegant', boheme: 'Bohemian', bohemian: 'Bohemian',
  minimaliste: 'Minimalist', minimalist: 'Minimalist',
  noir: 'Black', blanc: 'White', gris: 'Grey', beige: 'Beige', camel: 'Camel',
  marron: 'Brown', brun: 'Brown', brown: 'Brown', bleu_marine: 'Navy', navy: 'Navy',
  bleu: 'Blue', vert: 'Green', rouge: 'Red', rose: 'Pink', jaune: 'Yellow',
  violet: 'Purple', mauve: 'Purple', orange: 'Orange', kaki: 'Khaki',
  creme: 'Cream', dore: 'Gold', argent: 'Silver', bordeaux: 'Burgundy',
  pastel: 'Pastels', multicolore: 'Multicolor',
  robe: 'Dresses', robes: 'Dresses', jupe: 'Skirts', jupes: 'Skirts',
  short: 'Shorts', shorts: 'Shorts', jean: 'Jeans', jeans: 'Jeans',
  pantalon: 'Trousers', pantalons: 'Trousers', talons: 'Heels',
  chaussures_a_talons: 'High heels', baskets: 'Sneakers', basket: 'Sneakers',
  sneakers: 'Sneakers', costume: 'Suits', costumes: 'Suits',
  crop_top: 'Crop tops', crop_tops: 'Crop tops',
  hauts_courts: 'Crop tops', vetements_moulants: 'Tight-fitting clothes',
  vetements_larges: 'Oversized clothing', sans_manches: 'Sleeveless tops',
  accessoire: 'Accessories', accessoires: 'Accessories',
  travail: 'Work', bureau: 'Office', cours: 'Classes', universite: 'University',
  etudes: 'School / university', sorties: 'Going out', sortie: 'Going out',
  soiree: 'Evening events', soirees: 'Evening events',
  sport: 'Sports / fitness', gym: 'Gym', quotidien: 'Everyday',
  week_end: 'Weekends', loisirs: 'Leisure', maison: 'At home',
  ceremonie: 'Special occasions', ceremonies: 'Special occasions',
  formel: 'Formal events', occasions_speciales: 'Special occasions',
  jamais: 'Never', rarement: 'Rarely', parfois: 'Sometimes',
  souvent: 'Often', tres_souvent: 'Very often', toujours: 'Always',
  quotidiennement: 'Every day', chaque_jour: 'Every day',
  aucune: 'None', aucun: 'None', non: 'No', oui: 'Yes',
};
const DESCRIPTIONS_EN = {
  decontracte: 'Comfortable, easy, effortless everyday pieces',
  casual: 'Comfortable, easy, effortless everyday pieces',
  streetwear: 'Sneakers, oversized fits and urban energy',
  classique: 'Timeless pieces and polished essentials',
  classic: 'Timeless pieces and polished essentials',
  sportif: 'Activewear, functional fabrics, sporty looks',
  sporty: 'Activewear, functional fabrics, sporty looks',
  elegant: 'Refined outfits and sophisticated details',
  elegante: 'Refined outfits and sophisticated details',
  boheme: 'Flowy fabrics, patterns and artistic touches',
  bohemian: 'Flowy fabrics, patterns and artistic touches',
  minimaliste: 'Clean lines, neutrals and simple staples',
  minimalist: 'Clean lines, neutrals and simple staples',
};
const COLOR_HEX = {
  noir: '#24232a', black: '#24232a', blanc: '#fffdfa', white: '#fffdfa',
  gris: '#99989e', grey: '#99989e', gray: '#99989e', beige: '#e9d2af',
  camel: '#c49255', marron: '#754736', brun: '#754736', brown: '#754736',
  bleu_marine: '#263a63', navy: '#263a63', bleu: '#6a9ed2', blue: '#6a9ed2',
  vert: '#6caa7a', green: '#6caa7a', rouge: '#d95057', red: '#d95057',
  rose: '#ef8db1', pink: '#ef8db1', jaune: '#f4d25f', yellow: '#f4d25f',
  violet: '#a483cf', purple: '#a483cf', mauve: '#a483cf', orange: '#ed9756',
  kaki: '#898d5d', khaki: '#898d5d', creme: '#f8e8c8', cream: '#f8e8c8',
  bordeaux: '#873949', burgundy: '#873949', dore: '#d7a848', gold: '#d7a848',
  argent: '#b9bdc6', silver: '#b9bdc6', pastel: '#e8cde3',
  multicolore: 'conic-gradient(#ee9ac4, #f7d36d, #8cccb7, #819de6, #ee9ac4)',
  multicolor: 'conic-gradient(#ee9ac4, #f7d36d, #8cccb7, #819de6, #ee9ac4)',
};
const ICONS = [Shirt, Sparkles, Heart, Palette];
const EXIT_MS = 235;
const ENTER_MS = 365;
const INTRO_MS = 650;

function norm(value) {
  return String(value ?? '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/['’]/g, '').replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
}
function englishLabel(option) {
  const key = norm(option.key);
  const fromLabel = norm(option.label_fr || option.label_en || option.label || '');
  return option.label_en || ENGLISH[key] || ENGLISH[fromLabel]
    || (option.label_fr || option.label || option.key || '').replaceAll('_', ' ');
}
function englishDescription(option) {
  return option.description_en || DESCRIPTIONS_EN[norm(option.key)] || '';
}
function englishScale(label, i) {
  return ENGLISH[norm(label)] || ['Never', 'Rarely', 'Sometimes', 'Often', 'Very often'][i] || `Level ${i}`;
}
function colorOf(option) {
  return COLOR_HEX[norm(option.key)] || COLOR_HEX[norm(option.label_fr)] || '#ead2c8';
}

export default function StyleQuizPage() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [definition, setDefinition] = useState(null);
  const [answers, setAnswers] = useState(EMPTY);
  const [step, setStep] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retaking, setRetaking] = useState(false);
  const [view, setView] = useState('intro'); // intro -> launching -> quiz
  const [phase, setPhase] = useState('idle');
  const [direction, setDirection] = useState('next');
  const [soundOn, setSoundOn] = useState(true);
  const timers = useRef([]);
  const audio = useRef(null);
  const questionRef = useRef(null);

  useEffect(() => {
    let alive = true;
    Promise.all([fetchQuizDefinition(), fetchQuiz()])
      .then(([def, saved]) => {
        if (!alive) return;
        setDefinition(def);
        setRetaking(Boolean(saved?.completed));
        setAnswers(saved?.answers
          ? { ...EMPTY, ...saved.answers, quiz_version: def.version }
          : { ...EMPTY, quiz_version: def.version });
      })
      .catch(err => { if (alive) setError(err.message || 'Unable to load your quiz.'); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [user?.user_id]);

  useEffect(() => () => {
    timers.current.forEach(id => window.clearTimeout(id));
    if (audio.current) void audio.current.close().catch(() => {});
  }, []);

  const questions = definition?.questions || [];
  const current = questions[step];
  const selected = current && Array.isArray(answers[current.field]) ? answers[current.field] : [];
  const conflicts = useMemo(() => ({
    favorite_styles: new Set(answers.disliked_styles),
    disliked_styles: new Set(answers.favorite_styles),
    liked_colors: new Set(answers.avoided_colors),
    avoided_colors: new Set(answers.liked_colors),
  }), [answers]);
  const mode = current?.type;
  const isChoice = mode === 'ranked_choice' || mode === 'multi_choice';
  const isColor = current?.field === 'liked_colors' || current?.field === 'avoided_colors';
  const isLocked = busy || phase !== 'idle';
  const prompt = QUESTIONS_EN[current?.field];
  const progress = questions.length ? Math.round((step + 1) * 100 / questions.length) : 0;

  // All audio is synthesized locally after an explicit user click. No audio file/API.
  function playSound(kind = 'page') {
    if (!soundOn) return;
    try {
      const Ctor = window.AudioContext || window.webkitAudioContext;
      if (!Ctor) return;
      let ctx = audio.current;
      if (!ctx || ctx.state === 'closed') { ctx = new Ctor(); audio.current = ctx; }
      if (ctx.state === 'suspended') void ctx.resume().catch(() => {});
      const now = ctx.currentTime;
      if (kind === 'page' || kind === 'start') {
        const duration = kind === 'start' ? 0.26 : 0.17;
        const buf = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * duration), ctx.sampleRate);
        const samples = buf.getChannelData(0);
        for (let i = 0; i < samples.length; i++) {
          const p = i / samples.length;
          samples[i] = (Math.random() * 2 - 1) * (1 - p) ** 1.8;
        }
        const src = ctx.createBufferSource(); src.buffer = buf;
        const filter = ctx.createBiquadFilter(); filter.type = 'bandpass'; filter.Q.value = 0.9;
        filter.frequency.setValueAtTime(1700, now);
        filter.frequency.exponentialRampToValueAtTime(650, now + duration);
        const gain = ctx.createGain();
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.exponentialRampToValueAtTime(0.045, now + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + duration);
        src.connect(filter); filter.connect(gain); gain.connect(ctx.destination);
        src.start(now); src.stop(now + duration);
      }
      if (kind === 'pick' || kind === 'start' || kind === 'complete') {
        const notes = kind === 'complete' ? [587, 740, 880] : kind === 'start' ? [520, 659] : [720];
        notes.forEach((freq, i) => {
          const t = now + i * 0.075;
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = 'sine'; osc.frequency.setValueAtTime(freq, t);
          gain.gain.setValueAtTime(0.0001, t);
          gain.gain.exponentialRampToValueAtTime(0.022, t + 0.012);
          gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.12);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(t); osc.stop(t + 0.13);
        });
      }
    } catch { /* Audio is always optional. */ }
  }
  function schedule(callback, ms) {
    const id = window.setTimeout(callback, ms);
    timers.current.push(id);
  }
  function begin() {
    if (view !== 'intro' || loading || !questions.length) return;
    playSound('start'); setError(''); setView('launching');
    schedule(() => { setView('quiz'); setPhase('enter'); schedule(() => setPhase('idle'), ENTER_MS); }, INTRO_MS);
  }
  function toggle(key) {
    if (!current || isLocked || conflicts[current.field]?.has(key)) return;
    const already = selected.includes(key);
    if (!already && current.max_choices && selected.length >= current.max_choices) return;
    playSound('pick');
    setAnswers(old => {
      const list = Array.isArray(old[current.field]) ? old[current.field] : [];
      return { ...old, [current.field]: list.includes(key)
        ? list.filter(k => k !== key) : [...list, key] };
    });
  }
  function valid() {
    if (!current) return false;
    if (isChoice) return selected.length >= (current.min_choices || 0);
    if (mode === 'number' && answers.monthly_budget_tnd != null) {
      return Number.isFinite(Number(answers.monthly_budget_tnd)) && Number(answers.monthly_budget_tnd) >= 0;
    }
    return true;
  }
  function flip(to, dir) {
    if (isLocked || to < 0 || to >= questions.length) return;
    playSound('page'); setError(''); setDirection(dir); setPhase('exit');
    schedule(() => {
      setStep(to); setPhase('enter');
      schedule(() => { setPhase('idle'); questionRef.current?.focus({ preventScroll: true }); }, ENTER_MS);
    }, EXIT_MS);
  }
  async function next() {
    if (isLocked || !valid()) return;
    if (step < questions.length - 1) return flip(step + 1, 'next');
    setBusy(true); setError(''); playSound('complete');
    try {
      await saveQuiz(answers);
      navigate('/profile', { replace: true, state: { quizSaved: true } });
    } catch (err) { setError(err.message || 'Could not save your style. Please try again.'); }
    finally { setBusy(false); }
  }
  return (
    <main className={`dm-sq-page dm-sq-view-${view}`}>
      <div className="dm-sq-room" style={{ backgroundImage: `url("${quizRoom}")` }} aria-hidden="true" />
      <div className="dm-sq-rays" aria-hidden="true" />
      <div className="dm-sq-ambient" aria-hidden="true"><i/><i/><i/><i/></div>
      <header className="dm-sq-navbar">
        <button className="dm-sq-logo" type="button" onClick={() => navigate('/profile')} aria-label="DressMe home">Dress<span>Me</span><sup>✦</sup></button>
        <div className="dm-sq-nav-actions">
          <button className="dm-sq-audio" type="button" onClick={() => setSoundOn(v => !v)} aria-pressed={soundOn} aria-label={soundOn ? 'Mute effects' : 'Enable effects'}>
            {soundOn ? <Volume2 size={16}/> : <VolumeX size={16}/>} <span>Sound {soundOn ? 'on' : 'off'}</span>
          </button>
          <button className="dm-sq-back" type="button" onClick={() => navigate(retaking ? '/profile' : '/closet')}><ArrowLeft size={16}/> {retaking ? 'My Profile' : 'My Closet'}</button>
        </div>
      </header>

      <div className="dm-sq-stage">
        <div className="dm-sq-left">
          {(view === 'intro' || view === 'launching') ? (
            <section className={`dm-sq-intro ${view === 'launching' ? 'dm-sq-intro-out' : ''}`} aria-label="Welcome to the DressMe style quiz">
              <div className="dm-sq-intro-stamp"><Sparkles size={14}/> THE STYLE FILE · VOL. 01</div>
              <span className="dm-sq-intro-eyebrow">YOUR STORY STARTS HERE <span aria-hidden="true">✧</span></span>
              <h1 className="dm-sq-intro-title">Find your<br/><em>fashion era.</em><span aria-hidden="true">♡</span></h1>
              <p className="dm-sq-intro-subtitle">Your closet has a story. Let’s discover the style that feels <em>so you.</em></p>
              <div className="dm-sq-intro-sparkles" aria-hidden="true"><b>✧</b><b>✦</b><b>♡</b></div>
              <div className="dm-sq-intro-meta">
                <span><Heart size={17}/> Your style</span><i/> <span><Palette size={17}/> Your colors</span><i/> <span><Sparkles size={17}/> Your vibe</span>
              </div>
              <button type="button" className="dm-sq-start" disabled={loading || !questions.length || view !== 'intro'} onClick={begin}>
                <Play size={18} fill="currentColor"/> {loading ? 'Getting things ready…' : 'Start my style story'} <ArrowRight size={19}/>
                <span className="dm-sq-start-shine" aria-hidden="true"/>
              </button>
              {error && <p className="dm-sq-intro-error" role="alert">{error}</p>}
              <span className="dm-sq-intro-footnote">{questions.length || 7} little questions · no wrong answers · all you</span>
              <div className="dm-sq-intro-signature">As if! Your main-character moment starts now. <span>♡</span></div>
            </section>
          ) : (
            <section className="dm-sq-paper" aria-label="DressMe personal style quiz">
              <div className="dm-sq-paper-heading">
                <span className="dm-sq-eyebrow">✦ YOUR STYLE STORY ✦</span>
                <h1>Find your <em>fashion era.</em><span aria-hidden="true">♡</span></h1>
                <p>{retaking ? 'Your style can change. Let’s make it yours again.' : 'Your style story is just getting started.'}</p>
              </div>
              {!current ? (
                <div className="dm-sq-loading" role="status">Opening your style file…</div>
              ) : (
                <>
                  <div className="dm-sq-progress">
                    <div className="dm-sq-progress-top"><span>QUESTION {step + 1} OF {questions.length}</span><span>{progress}%</span></div>
                    <div className="dm-sq-progress-track"><i style={{ width: `${progress}%` }} /></div>
                    <div className="dm-sq-progress-points" aria-hidden="true">{questions.map((q, idx) => <span key={q.field || idx} className={idx <= step ? 'reached' : ''}/>)}</div>
                  </div>
                  <div className={`dm-sq-sheet dm-sq-sheet-${phase} dm-sq-sheet-${direction}`}>
                    <div className="dm-sq-question-meta"><span className="dm-sq-number">{String(step + 1).padStart(2, '0')}</span><span>{prompt?.label || 'GET TO KNOW YOU'}</span><Sparkles size={18}/></div>
                    <h2 ref={questionRef} tabIndex={-1} className="dm-sq-question" aria-live="polite">{prompt?.title || current.prompt_en || 'Tell us about your style'}</h2>
                    <p className="dm-sq-help">{prompt?.help || current.help_en || 'Pick what feels most like you.'}</p>
                    {isChoice && (
                      <div className={`dm-sq-choices ${isColor ? 'dm-sq-colors' : ''} ${!isColor && current.options.length > 8 ? 'dm-sq-choices-compact' : ''}`}
                        style={{ '--sq-count': current.options.length }}>
                        {current.options.map((option, index) => {
                          const rank = selected.indexOf(option.key);
                          const chosen = rank >= 0;
                          const conflict = !chosen && Boolean(conflicts[current.field]?.has(option.key));
                          const reached = !chosen && current.max_choices && selected.length >= current.max_choices;
                          const Icon = ICONS[index % ICONS.length];
                          return (
                            <button type="button" key={option.key} disabled={conflict || isLocked}
                              className={`dm-sq-choice ${isColor ? 'dm-sq-color-choice' : ''} ${chosen ? 'is-selected' : ''} ${reached ? 'is-at-limit' : ''}`}
                              aria-pressed={chosen} title={conflict ? 'Already selected in a previous answer' : reached ? 'Deselect another option to choose this one' : undefined}
                              onClick={() => toggle(option.key)} style={{ '--sq-delay': `${Math.min(index, 15) * 35}ms` }}>
                              {isColor ? (
                                <span className="dm-sq-swatch" style={{ background: colorOf(option) }} aria-hidden="true" />
                              ) : (
                                <span className="dm-sq-choice-icon" aria-hidden="true"><Icon size={21} strokeWidth={1.65}/></span>
                              )}
                              <span className="dm-sq-choice-text"><strong>{englishLabel(option)}</strong>
                                {!isColor && englishDescription(option) && <small>{englishDescription(option)}</small>}
                              </span>
                              <span className="dm-sq-mark" aria-hidden="true">
                                {chosen ? (mode === 'ranked_choice' ? rank + 1 : <Check size={17} strokeWidth={3}/>) : <Heart size={15}/>}
                              </span>
                              <span className="dm-sq-choice-glint" aria-hidden="true">✧</span>
                            </button>
                          );
                        })}
                      </div>
                    )}
                    {mode === 'frequency' && (
                      <div className="dm-sq-frequency">
                        {current.options.map((opt, idx) => (
                          <div className="dm-sq-frequency-row" key={opt.key}>
                            <span className="dm-sq-frequency-num">0{idx + 1}</span>
                            <strong>{englishLabel(opt)}</strong>
                            <div className="dm-sq-frequency-buttons" role="group" aria-label={`How often: ${englishLabel(opt)}`}>
                              {(current.scale_labels_fr || []).map((label, i) => {
                                const active = Number(answers.occasion_frequency?.[opt.key] ?? 0) === i;
                                return <button key={i} type="button" title={englishScale(label, i)}
                                  aria-label={englishScale(label, i)} aria-pressed={active} disabled={isLocked}
                                  className={active ? 'active' : ''} onClick={() => {
                                    playSound('pick');
                                    setAnswers(old => ({ ...old, occasion_frequency: { ...old.occasion_frequency, [opt.key]: i } }));
                                  }}>{i}</button>;
                              })}
                            </div>
                          </div>
                        ))}
                        <span className="dm-sq-frequency-legend">0 = Never · higher numbers = more often</span>
                      </div>
                    )}
                    {mode === 'number' && (
                      <div className="dm-sq-budget">
                        <div className="dm-sq-budget-emblem"><Wallet size={36}/><Sparkles size={17}/></div>
                        <label htmlFor="dm-sq-monthly-budget">YOUR MONTHLY FASHION BUDGET</label>
                        <div className="dm-sq-budget-control"><input id="dm-sq-monthly-budget" type="number" min="0" step="0.001" inputMode="decimal" disabled={isLocked} placeholder="e.g. 250"
                          value={answers.monthly_budget_tnd ?? ''} onChange={e => setAnswers(old => ({ ...old, monthly_budget_tnd: e.target.value === '' ? null : Number(e.target.value) }))}/><span>TND / month</span></div>
                        <p>Spend with intention. Your budget can always be updated in My Profile.</p>
                      </div>
                    )}
                  </div>
                  {error && <p className="dm-sq-error" role="alert">{error}</p>}
                  <footer className="dm-sq-footer">
                    <button className="dm-sq-previous" type="button" disabled={step === 0 || isLocked} onClick={() => flip(step - 1, 'previous')}><ArrowLeft size={18}/> Previous</button>
                    <span className="dm-sq-count" aria-live="polite">{isChoice ? `${selected.length}${current.max_choices ? ` / ${current.max_choices}` : ''} selected` : 'The best part? Being you ♡'}</span>
                    <button className="dm-sq-next" type="button" disabled={!valid() || isLocked} onClick={next}>{busy ? 'Saving…' : step === questions.length - 1 ? 'Save my style' : 'Next question'}{step === questions.length - 1 ? <Heart size={18}/> : <ArrowRight size={18}/>}</button>
                  </footer>
                </>
              )}
            </section>
          )}
        </div>
        <aside className="dm-sq-cher" aria-hidden="true"><div className="dm-sq-cher-halo"/><div className="dm-sq-cher-script">As if! <span>♡</span></div></aside>
      </div>
    </main>
  );
}
