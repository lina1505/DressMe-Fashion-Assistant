// « Pourquoi cette tenue ? » (P2 / M3) : score calibré du modèle, faits de mode structurés et explication
// FR/EN vérifiée par le claim validator. Le score du modèle et les faits des règles sont affichés séparément.
import { useState } from 'react';
import { explainOutfit } from '../api/m3Api';
import './M3.css';

const BAND = {
  high: { fr: 'Bonne association', en: 'Good match', cls: 'm3-band-high' },
  medium: { fr: 'Association incertaine', en: 'Uncertain match', cls: 'm3-band-medium' },
  low: { fr: 'Association inhabituelle', en: 'Unusual combination', cls: 'm3-band-low' },
};
const FACET = {
  model_compatibility: { fr: 'Modèle', en: 'Model' }, color_harmony: { fr: 'Couleurs', en: 'Colours' },
  style_coherence: { fr: 'Styles', en: 'Styles' }, season: { fr: 'Saison', en: 'Season' },
  context: { fr: 'Occasion & météo', en: 'Occasion & weather' }, personal_style: { fr: 'Ton style', en: 'Your style' },
};
const STATUS = { positive: ['✓', 'm3-ok'], neutral: ['~', 'm3-mid'], negative: ['✗', 'm3-ko'], unknown: ['?', 'm3-unk'] };

// Contexte M4 ({occasion, temp_c}) → contexte M3 ({occasion, temperature_c})
const m3Context = ctx => (ctx ? { occasion: ctx.occasion, temperature_c: ctx.temp_c } : undefined);

export default function M3Explain({ outfit, context }) {
  const [lang, setLang] = useState('fr');
  const [state, setState] = useState({ loading: false, error: null, data: null, open: false });
  const ids = [...(outfit.items || []), ...(outfit.accessories || [])]
    .filter(it => it.source !== 'product' && it.item_id).map(it => it.item_id);

  const load = async (l = lang) => {
    setState(s => ({ ...s, loading: true, error: null, open: true }));
    try {
      const data = await explainOutfit({ item_ids: ids, lang: l, context: m3Context(context) });
      setState({ loading: false, error: null, data, open: true });
    } catch (error) { setState({ loading: false, error, data: null, open: true }); }
  };
  const switchLang = l => { setLang(l); load(l); };

  if (ids.length < 2) return null;
  if (!state.open) {
    return <button className="m3-why" onClick={() => load()}>Pourquoi cette tenue ? <span aria-hidden="true">✦</span></button>;
  }
  const d = state.data;
  const comp = d?.evidence?.compatibility;
  const band = comp && BAND[comp.band];
  return (
    <div className="m3-panel" aria-live="polite">
      <div className="m3-head">
        <span className="dm-closet-eyebrow">M3 · COMPATIBILITÉ & EXPLICATION</span>
        <div className="m3-lang" role="group" aria-label="Langue">
          {['fr', 'en'].map(l => <button key={l} className={l === lang ? 'on' : ''} onClick={() => switchLang(l)}>{l.toUpperCase()}</button>)}
        </div>
        <button className="m3-close" onClick={() => setState(s => ({ ...s, open: false }))} aria-label="Fermer">×</button>
      </div>
      {state.loading && <p className="p5-muted">Analyse de la tenue…</p>}
      {state.error && <p className="p5-error"><strong>{state.error.code || "ERROR"}</strong> — {state.error.message}</p>}
      {d && (
        <>
          <div className="m3-score">
            <span className={`m3-band ${band?.cls || ''}`}>{band ? band[lang] : (comp?.band || '—')}</span>
            <strong>{Math.round((comp?.score || 0) * 100)}%</strong>
            <small title="Probabilité calibrée que la tenue entière soit cohérente (modèle Siamese de M3, calibré sur Polyvore)">
              {lang === 'fr' ? 'compatibilité de la tenue (M3)' : 'outfit compatibility (M3)'}
            </small>
          </div>
          <div className="m3-facts">
            {(d.evidence?.facts || []).map(f => {
              const [icon, cls] = STATUS[f.status] || STATUS.unknown;
              return (
                <span key={f.facet} className={`m3-fact ${cls}${f.derived_from_model ? ' m3-fact-model' : ''}`}
                      title={`${f.label} — source : ${f.source}`}>
                  <b>{icon}</b> {FACET[f.facet]?.[lang] || f.facet}
                </span>
              );
            })}
          </div>
          <div className="m3-text">
            {(d.explanation?.text || '').split('\n').filter(Boolean).map((line, k) => (
              line.startsWith('- ') ? <p key={k} className="m3-bullet">{line.slice(2)}</p>
                : <p key={k} className={k === 0 ? 'm3-lead' : ''}>{line}</p>
            ))}
          </div>
          <p className="m3-foot">
            {d.explanation?.validated
              ? (lang === 'fr' ? '✓ Chaque phrase est vérifiée contre les faits calculés.' : '✓ Every sentence is checked against the computed facts.')
              : (lang === 'fr' ? '⚠ Explication non validée.' : '⚠ Explanation not validated.')}
            {' '}{lang === 'fr' ? 'Seule la pastille « Modèle » vient du réseau appris ; les autres sont des règles de mode.'
              : 'Only the “Model” chip comes from the learned network; the others are fashion rules.'}
            {' '}{lang === 'fr'
              ? `« Paires » sur la carte = moyenne des ${d.evidence?.compatibility?.pairs?.length || 0} paires de pièces ; la note RECO /100 est le classement du générateur (compatibilité + ton style + contexte).`
              : `“Paires” on the card = average over the ${d.evidence?.compatibility?.pairs?.length || 0} item pairs; the RECO /100 mark is the generator's ranking (compatibility + your style + context).`}
          </p>
        </>
      )}
    </div>
  );
}
