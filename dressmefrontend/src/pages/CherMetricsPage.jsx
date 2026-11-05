// Dev dashboard: how Cher's agent behaves. Aggregates (latency, tokens, tools, LLM providers) + a timeline of any single turn
// showing which LLM call asked for which tool, in parallel or not, how long each took, and what came back.
// Route to add: <Route path="/cher-metrics" element={<CherMetricsPage />} />
import React, { useCallback, useEffect, useState } from 'react';
import { fetchRun, fetchRuns, fetchSummary } from '../services/metrics';
import './CherMetricsPage.css';

const fmt = (v, unit = '') => (v === null || v === undefined ? '–' : `${typeof v === 'number' ? (Number.isInteger(v) ? v : v.toFixed(1)) : v}${unit}`);
const pctf = v => (v === null || v === undefined ? '–' : `${Math.round(v * 100)}%`);
const ms = v => (v === null || v === undefined ? '–' : v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`);

function Kpi({ label, value, hint }) { return <div className="cm-kpi"><span>{label}</span><strong>{value}</strong>{hint && <small>{hint}</small>}</div>; }

function Table({ head, rows }) {
  return (
    <div className="cm-table-wrap"><table className="cm-table"><thead><tr>{head.map(h => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody></table></div>
  );
}

function Waterfall({ run }) {
  const total = Math.max(run.latency_ms, 1);
  const rows = [
    ...run.llm_calls.map(c => ({ t: c.t_start_ms, d: c.latency_ms, kind: c.ok ? 'llm' : 'err', label: `LLM · ${c.stage}${c.stage === 'agent' ? ` #${c.step}` : ''}`, sub: `${c.provider}:${c.model} · ${fmt(c.prompt_tokens)}→${fmt(c.completion_tokens)} tok${c.ok ? '' : ` · ${c.error_kind}`}`, detail: (c.requested_calls || []).map(x => `${x.name}(${x.args})`).join('\n') || c.thought })),
    ...run.tool_calls.map(t => ({ t: t.t_start_ms, d: t.ms, kind: t.status === 'ok' ? 'tool' : t.status === 'duplicate' ? 'dup' : 'err', label: `${t.name}`, sub: `step ${t.step} · ${t.status}${t.parallel > 1 ? ` · ${t.parallel} in parallel` : ''}`, detail: `${t.args}\n→ ${t.error || t.result || ''}` })),
    ...run.backend_calls.map(b => ({ t: b.t_start_ms, d: b.ms, kind: 'be', label: `   ↳ ${b.name}`, sub: `from ${b.tool || '?'}${b.ok ? '' : ' · failed'}`, detail: '' })),
  ].sort((a, b) => (a.t || 0) - (b.t || 0));
  return (
    <div className="cm-waterfall" role="list">
      {rows.map((r, i) => (
        <div className="cm-wf-row" key={i} role="listitem" title={r.detail}>
          <div className="cm-wf-label"><b>{r.label}</b><small>{r.sub}</small></div>
          <div className="cm-wf-track"><span className={`cm-bar cm-${r.kind}`} style={{ left: `${((r.t || 0) / total) * 100}%`, width: `${Math.max(0.6, (r.d / total) * 100)}%` }} /><em>{ms(r.d)}</em></div>
        </div>
      ))}
      <div className="cm-wf-axis"><span>0</span><span>{ms(total)}</span></div>
    </div>
  );
}

function RunDetail({ run }) {
  return (
    <section className="cm-card">
      <h2>Turn <code>{run.request_id}</code> <span className={`cm-pill cm-route-${run.route}`}>{run.route}</span></h2>
      <p className="cm-muted">“{run.text}” → {run.intent?.name}/{run.intent?.language} ({run.intent?.source}) · {ms(run.latency_ms)} · {fmt(run.totals.total_tokens)} tokens · {run.totals.llm_calls} LLM calls · {run.totals.tool_calls} tool calls</p>
      {run.answer && <p className="cm-answer">{run.answer}</p>}
      <div className="cm-legend"><i className="cm-llm" /> LLM call <i className="cm-tool" /> tool ok <i className="cm-dup" /> duplicate <i className="cm-err" /> error / rejected <i className="cm-be" /> internal service</div>
      <Waterfall run={run} />
      <h3>Agent steps</h3>
      <Table head={['Step', 'Outcome', 'LLM', 'Tools requested', 'Model thought']} rows={run.steps.map(s => [s.step + (s.attempt > s.step ? ` (attempt ${s.attempt})` : ''), s.outcome + (s.forced ? ' · forced final' : ''), ms(s.llm_ms), (s.calls || []).join(', ') || '–', (s.thought || s.error || '').slice(0, 140)])} />
      <h3>Tool calls</h3>
      <Table head={['Step', 'Tool', 'Status', 'Time', 'Arguments', 'Result / error']} rows={run.tool_calls.map(t => [t.step, t.name, t.status, ms(t.ms), <code key="a">{t.args}</code>, (t.error || t.result || '').slice(0, 160)])} />
      <h3>LLM calls</h3>
      <Table head={['Stage', 'Provider', 'Latency', 'Prompt', 'Completion', 'Reasoning', 'Finish', 'Retries / 429 wait']} rows={run.llm_calls.map(c => [`${c.stage}${c.stage === 'agent' ? ` #${c.step}` : ''}`, `${c.provider}:${c.model}`, ms(c.latency_ms), fmt(c.prompt_tokens), fmt(c.completion_tokens), fmt(c.reasoning_tokens), c.finish_reason || c.error_kind || '–', `${c.attempts - 1} / ${fmt(c.rate_wait_s, 's')}`])} />
    </section>
  );
}

export default function CherMetricsPage() {
  const [summary, setSummary] = useState(null);
  const [runs, setRuns] = useState([]);
  const [selected, setSelected] = useState(null);
  const [limit, setLimit] = useState(200);
  const [auto, setAuto] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const [s, r] = await Promise.all([fetchSummary(limit), fetchRuns(50)]);
      setSummary(s); setRuns(r.runs); setError('');
    } catch (e) { setError(e.status === 404 ? 'restricted' : e.message); }
  }, [limit]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!auto) return undefined; const id = setInterval(load, 10000); return () => clearInterval(id); }, [auto, load]);
  const open = async id => { try { setSelected(await fetchRun(id)); window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { setError(e.message); } };

  if (error === 'restricted') return <main className="cm-page"><h1>Cher metrics</h1><p className="cm-muted">These metrics are restricted. On the server set <code>ASSISTANT_METRICS_OPEN=1</code> (development) or add your user id to <code>ASSISTANT_METRICS_USER_IDS</code>, then restart the backend.</p></main>;
  const s = summary;
  return (
    <main className="cm-page">
      <header className="cm-head">
        <h1>Cher · agent metrics</h1>
        <div className="cm-controls">
          <select value={limit} onChange={e => setLimit(Number(e.target.value))} aria-label="Window">{[50, 200, 500].map(n => <option key={n} value={n}>last {n} turns</option>)}</select>
          <label><input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} /> auto-refresh</label>
          <button onClick={load}>Refresh</button>
        </div>
      </header>
      {error && error !== 'restricted' && <p className="cm-err-text">{error}</p>}
      {!s || !s.runs ? <p className="cm-muted">No turns recorded yet. Chat with Cher, then refresh.</p> : (
        <>
          <section className="cm-kpis">
            <Kpi label="Turns" value={s.runs} hint={Object.entries(s.routes).map(([k, v]) => `${k} ${v}`).join(' · ')} />
            <Kpi label="Error rate" value={pctf(s.error_rate)} hint={`ask rate ${pctf(s.ask_rate)}`} />
            <Kpi label="Latency p50 / p95" value={`${ms(s.latency_ms.total.p50)} / ${ms(s.latency_ms.total.p95)}`} hint={`understand ${ms(s.latency_ms.understand.p50)} · agent ${ms(s.latency_ms.agent.p50)}`} />
            <Kpi label="Tokens / turn" value={fmt(s.tokens.per_turn.avg)} hint={`p95 ${fmt(s.tokens.per_turn.p95)} · total ${s.tokens.total}`} />
            <Kpi label="LLM calls / turn" value={fmt(s.llm.per_turn.avg)} hint={`failover turns ${s.llm.failover_turns}`} />
            <Kpi label="Steps / turn" value={fmt(s.agent.steps.avg)} hint={`${fmt(s.agent.tool_calls_per_turn.avg)} tool calls`} />
            <Kpi label="Clean runs" value={pctf(s.agent.clean_run_rate)} hint="no replan, invalid, duplicate" />
            <Kpi label="Satisfaction" value={pctf(s.feedback.satisfaction)} hint={`👍 ${s.feedback.up} · 👎 ${s.feedback.down}`} />
          </section>

          {selected && <RunDetail run={selected} />}

          <section className="cm-card"><h2>How the agent calls tools</h2>
            <Table head={['Tool', 'Calls', 'OK', 'Statuses', 'p50', 'p95', 'Top errors']} rows={Object.entries(s.tools).map(([n, t]) => [n, t.calls, pctf(t.ok_rate), Object.entries(t.status).map(([k, v]) => `${k} ${v}`).join(', '), ms(t.latency_ms.p50), ms(t.latency_ms.p95), t.top_errors.map(e => e[0]).join(' | ')])} />
            <h3>Most common sequences <small className="cm-muted">(+ parallel in one step, ✗ failed call)</small></h3>
            <Table head={['Count', 'Sequence']} rows={s.tool_sequences.map(q => [q.count, q.sequence])} />
            <h3>Agent quality signals</h3>
            <Table head={['Valid calls', 'Invalid', 'Duplicates', 'Replans', 'Forced final', 'No-tool turns', 'Relaxed constraints', 'Assumptions']} rows={[[pctf(s.agent.valid_call_rate), pctf(s.agent.invalid_call_rate), pctf(s.agent.duplicate_call_rate), pctf(s.agent.replan_rate), pctf(s.agent.forced_final_rate), pctf(s.agent.no_tool_turn_rate), pctf(s.agent.relaxed_constraints_rate), pctf(s.agent.assumption_rate)]]} />
          </section>

          <section className="cm-card"><h2>LLM providers</h2>
            <Table head={['Model', 'Calls', 'Errors', 'p50', 'p95', 'Avg prompt tok', 'Completion', 'Reasoning', 'tok/s', '429 wait', 'Finish']} rows={Object.entries(s.llm.by_model).map(([n, m]) => [n, m.calls, `${m.errors} ${Object.keys(m.error_kinds).join(',')}`, ms(m.latency_ms.p50), ms(m.latency_ms.p95), fmt(m.avg_prompt_tokens), m.completion_tokens, m.reasoning_tokens, fmt(m.tokens_per_s), fmt(m.rate_wait_s, 's'), Object.entries(m.finish).map(([k, v]) => `${k} ${v}`).join(', ')])} />
            <Table head={['Stage', 'Calls', 'Tokens', 'p50 latency']} rows={Object.entries(s.llm.by_stage).map(([k, v]) => [k, v.calls, v.tokens, ms(v.latency_ms.p50)])} />
          </section>

          <section className="cm-card"><h2>Internal services called by tools</h2>
            <Table head={['Service', 'Calls', 'OK', 'p50', 'p95']} rows={Object.entries(s.backends).map(([n, b]) => [n, b.calls, pctf(b.ok_rate), ms(b.latency_ms.p50), ms(b.latency_ms.p95)])} />
          </section>

          <section className="cm-card"><h2>Recent turns <small className="cm-muted">(click to open the timeline)</small></h2>
            <Table head={['Message', 'Route', 'Intent', 'Time', 'Tokens', 'Tools', '']} rows={runs.map(r => [
              <button key={r.request_id} className="cm-link" onClick={() => open(r.request_id)}>{(r.text || r.request_id).slice(0, 60)}</button>,
              r.route, r.intent?.name || '–', ms(r.latency_ms), fmt(r.totals?.total_tokens), r.tools.join(' → ') || '–', r.feedback ? (r.feedback.rating === 'up' ? '👍' : '👎') : ''])} />
          </section>
        </>
      )}
    </main>
  );
}
