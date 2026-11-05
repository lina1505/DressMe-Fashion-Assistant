// « Why? » d'une paire de My Wardrobe cleanup (P2 / M3) : pourquoi M3 juge deux pièces doublons, très proches ou
// différentes. Le verdict est exactement la décision de M3 (similarité ≥ seuil de la catégorie + porte de couleur) ;
// les autres pastilles (motif, styles, saisons) sont des faits complémentaires, non utilisés pour décider.
import { useEffect, useState } from 'react';
import { explainSimilarity } from '../api/m3Api';
import './M3.css';

const VERDICT = {
  duplicate: { fr: 'Doublon probable', en: 'Likely duplicate', cls: 'm3-band-low' },
  similar: { fr: 'Très proches', en: 'Very similar', cls: 'm3-band-medium' },
  different: { fr: 'Différentes', en: 'Different', cls: 'm3-band-high' },
};
const L = {
  en: {
    decides: 'What sets the verdict', compared: 'Other details to help you judge · not part of the verdict',
    visual: 'Visual similarity', threshold: 'duplicate threshold', colour: 'Main colour', type: 'Item type',
    details: 'Details', styles: 'Styles', seasons: 'Seasons',
    vis: { above_threshold: 'Above the duplicate threshold', close_to_threshold: 'Close to the threshold',
           far_from_threshold: 'Far below the threshold', no_threshold: 'Different categories: no threshold' },
    col: { same_color: 'Same colour', close_color: 'Close colours', different_color: 'Clearly different — blocks a duplicate',
           unknown_color: 'Colour not detected on one photo' },
    cat: { same_type: 'Same type', same_category_other_type: 'Same category, different type',
           different_category: 'Different categories — never a duplicate' },
    attr: { pattern: 'Pattern', sleeve_length: 'Sleeves', collar: 'Collar' },
    notDetected: 'Not detected on these photos', common: 'in common', none: 'Nothing in common',
    soft: 'Soft signal: this category’s threshold is less reliable',
  },
  fr: {
    decides: 'Ce qui fixe le verdict', compared: 'Autres détails pour t’aider à juger · n’entrent pas dans le verdict',
    visual: 'Similarité visuelle', threshold: 'seuil de doublon', colour: 'Couleur principale', type: 'Type de pièce',
    details: 'Détails', styles: 'Styles', seasons: 'Saisons',
    vis: { above_threshold: 'Au-dessus du seuil de doublon', close_to_threshold: 'Proche du seuil',
           far_from_threshold: 'Loin sous le seuil', no_threshold: 'Catégories différentes : pas de seuil' },
    col: { same_color: 'Même couleur', close_color: 'Couleurs proches', different_color: 'Nettement différentes — empêche le doublon',
           unknown_color: 'Couleur non détectée sur une photo' },
    cat: { same_type: 'Même type', same_category_other_type: 'Même catégorie, type différent',
           different_category: 'Catégories différentes — jamais un doublon' },
    attr: { pattern: 'Motif', sleeve_length: 'Manches', collar: 'Col' },
    notDetected: 'Non détectés sur ces photos', common: 'en commun', none: 'Rien en commun',
    soft: 'Signal souple : le seuil de cette catégorie est moins fiable',
  },
};
const VAL_FR = { plain: 'uni', solid: 'uni', striped: 'rayé', checked: 'à carreaux', plaid: 'à carreaux', floral: 'fleuri',
  printed: 'imprimé', graphic: 'graphique', dotted: 'à pois', 'polka dot': 'à pois', sleeveless: 'sans manches',
  short: 'courtes', 'short sleeve': 'courtes', 'elbow length': 'mi-longues', 'three quarter': 'trois-quarts',
  'wrist length': 'longues', long: 'longues', present: 'avec', absent: 'sans', summer: 'été', winter: 'hiver',
  spring: 'printemps', autumn: 'automne',
  black: 'noir', white: 'blanc', grey: 'gris', beige: 'beige', cream: 'crème', brown: 'marron', camel: 'camel',
  navy: 'bleu marine', denim: 'jean', blue: 'bleu', 'light blue': 'bleu clair', red: 'rouge', burgundy: 'bordeaux',
  pink: 'rose', orange: 'orange', yellow: 'jaune', mustard: 'moutarde', green: 'vert', olive: 'olive', khaki: 'kaki',
  teal: 'bleu canard', purple: 'violet', lavender: 'lavande', gold: 'doré', silver: 'argenté' };
const TONE = { positive: 'm3-tone-ok', neutral: 'm3-tone-mid', negative: 'm3-tone-ko', unknown: 'm3-tone-unk' };
const pct = x => `${Math.round(x * 100)}%`;
const word = (v, lang) => { const k = String(v).replace(/_/g, ' '); return lang === 'fr' ? (VAL_FR[k] || k) : k; };

function Row({ tone, label, value, caption, warn, children }) {
  return (
    <div className={`m3-row ${TONE[tone] || ''}`}>
      <span className="m3-row-label">{label}</span>
      <div className="m3-row-main">{children}</div>
      <strong className="m3-row-value">{value}</strong>
      {caption && <small className="m3-row-cap">{caption}</small>}
      {warn && <small className="m3-row-cap m3-row-warn">{warn}</small>}
    </div>
  );
}

function Gauge({ f, t }) {
  const thr = f.details?.threshold;
  return (
    <Row tone={f.status} label={t.visual} value={pct(f.value)}
         caption={`${t.vis[f.label] || f.label}${thr != null ? ` (${pct(thr)})` : ''}`}
         warn={f.details?.threshold_reliable === false ? t.soft : null}>
      <div className="m3-gauge" role="img" aria-label={`${t.visual} ${pct(f.value)}${thr != null ? `, ${t.threshold} ${pct(thr)}` : ''}`}>
        <span className="m3-gauge-fill" style={{ width: `${Math.max(0, Math.min(1, f.value)) * 100}%` }} />
        {thr != null && <span className="m3-gauge-thr" style={{ left: `${thr * 100}%` }} title={`${t.threshold} ${pct(thr)}`}><em>{pct(thr)}</em></span>}
      </div>
    </Row>
  );
}

function Colour({ f, t, lang }) {
  const d = f.details || {};
  const sw = (name, hex) => (
    <span className="m3-swatch"><i style={hex ? { background: hex } : undefined} className={hex ? '' : 'm3-swatch-none'} />{name ? word(name, lang) : '—'}</span>
  );
  return (
    <Row tone={f.status} label={t.colour} value={d.delta_e != null ? `ΔE ${d.delta_e}` : ''}
         caption={`${t.col[f.label] || f.label}${d.gate != null && f.status !== 'unknown' ? ` · ${lang === 'fr' ? 'limite' : 'limit'} ΔE ${d.gate}` : ''}`}>
      <div className="m3-swatches">{sw(d.color_a, d.hex_a)}<span className="m3-vs" aria-hidden="true">↔</span>{sw(d.color_b, d.hex_b)}</div>
    </Row>
  );
}

function ItemType({ f, t }) {
  const d = f.details || {};
  const name = x => (x || '—').replace(/_/g, ' ');
  return (
    <Row tone={f.status} label={t.type} caption={t.cat[f.label] || f.label}>
      <div className="m3-pair-tags"><b>{name(d.type_a || d.category_a)}</b>
        <span aria-hidden="true">{f.status === 'positive' ? '=' : '≠'}</span><b>{name(d.type_b || d.category_b)}</b></div>
    </Row>
  );
}

function Details({ f, t, lang }) {
  const rows = [...(f.details?.same || []).map(r => ({ ...r, ok: true })), ...(f.details?.different || []).map(r => ({ ...r, ok: false }))];
  return (
    <div className="m3-mini">
      <span className="m3-mini-title">{t.details}</span>
      {rows.length === 0 ? <small className="m3-muted">{t.notDetected}</small> : (
        <ul className="m3-checks">
          {rows.map(r => (
            <li key={r.attribute} className={r.ok ? 'ok' : 'ko'}>
              <b aria-hidden="true">{r.ok ? '✓' : '✗'}</b> {t.attr[r.attribute] || r.attribute}{' '}
              <span>{r.ok ? word(r.a, lang) : `${word(r.a, lang)} / ${word(r.b, lang)}`}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Tags({ f, title, t, lang }) {
  if (!f || f.status === 'unknown') {
    return <div className="m3-mini"><span className="m3-mini-title">{title}</span><small className="m3-muted">{t.notDetected}</small></div>;
  }
  const d = f.details;
  const all = [...new Set([...d.a, ...d.b])];
  return (
    <div className="m3-mini">
      <span className="m3-mini-title">{title} <em>{d.common.length ? `· ${d.common.length} ${t.common}` : `· ${t.none}`}</em></span>
      <div className="m3-tags">
        {all.map(x => <span key={x} className={d.common.includes(x) ? 'on' : ''}>{word(x, lang)}</span>)}
      </div>
    </div>
  );
}

export default function SimilarityWhy({ a, b }) {
  const [lang, setLang] = useState('en');
  const [state, setState] = useState({ key: null, error: null, data: null });
  const key = `${a}|${b}|${lang}`;

  useEffect(() => {
    let alive = true;
    explainSimilarity({ item_a: a, item_b: b, lang })
      .then(data => alive && setState({ key, error: null, data }))
      .catch(error => alive && setState({ key, error, data: null }));
    return () => { alive = false; };
  }, [a, b, lang, key]);

  const loading = state.key !== key;
  const d = state.data;
  const v = d && VERDICT[d.evidence.verdict];
  return (
    <div className="m3-panel m3-sim-why" aria-live="polite">
      <div className="m3-head">
        <span className="dm-closet-eyebrow">M3 · {lang === 'fr' ? 'POURQUOI ?' : 'WHY?'}</span>
        <div className="m3-lang" role="group" aria-label="Language">
          {['en', 'fr'].map(l => <button key={l} className={l === lang ? 'on' : ''} onClick={() => setLang(l)}>{l.toUpperCase()}</button>)}
        </div>
      </div>
      {loading && <p className="p5-muted">{lang === 'fr' ? 'Analyse de la paire…' : 'Analysing the pair…'}</p>}
      {state.error && !loading && <p className="p5-error"><strong>{state.error.code}</strong> — {state.error.message}</p>}
      {d && !loading && (
        <>
          <div className="m3-score">
            <span className={`m3-band ${v?.cls || ''}`}>{v ? v[lang] : d.evidence.verdict}</span>
          </div>
          {/* verdict en une phrase (+ avertissement de seuil) ; les points détaillés sont dans le panneau ci-dessous */}
          <div className="m3-text">
            {d.explanation.text.split('\n').filter(l => l && !l.startsWith('- ') && !l.trim().endsWith(':')).map((line, k) => (
              <p key={k} className={k === 0 ? 'm3-lead' : 'm3-row-warn'}>{line}</p>
            ))}
          </div>
          {(() => {
            const t = L[lang], F = k => d.evidence.facts.find(f => f.facet === k);
            return (
              <>
                <p className="m3-section">{t.decides}</p>
                <div className="m3-decide">
                  {F('visual_similarity') && <Gauge f={F('visual_similarity')} t={t} />}
                  {F('color_match') && <Colour f={F('color_match')} t={t} lang={lang} />}
                  {F('category_match') && <ItemType f={F('category_match')} t={t} />}
                </div>
                <p className="m3-section">{t.compared}</p>
                <div className="m3-compared">
                  {F('attribute_match') && <Details f={F('attribute_match')} t={t} lang={lang} />}
                  <Tags f={F('style_overlap')} title={t.styles} t={t} lang={lang} />
                  <Tags f={F('season_overlap')} title={t.seasons} t={t} lang={lang} />
                </div>
              </>
            );
          })()}
          {d.explanation.validated && (
            <p className="m3-foot">{lang === 'fr' ? '✓ Texte vérifié contre les faits calculés.' : '✓ Text checked against the computed facts.'}</p>
          )}
        </>
      )}
    </div>
  );
}
