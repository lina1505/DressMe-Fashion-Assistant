"""Report on Cher's agent / LLM / tool metrics, offline, from the JSONL file the backend writes.

    cd dressmebackend
    python scripts/assistant_metrics_report.py                       # summary of the last 200 turns
    python scripts/assistant_metrics_report.py --last                # + timeline of the most recent turn (which tool, when, how long)
    python scripts/assistant_metrics_report.py --run <request_id>    # timeline of one turn
    python scripts/assistant_metrics_report.py --json > summary.json # the raw aggregate (for the report / charts)
    python scripts/assistant_metrics_report.py --file logs/assistant_metrics.jsonl --limit 500
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.modules.assistant.telemetry import MetricsStore, format_run_trace, summarize          # noqa: E402


def _row(label, d, unit="ms"):
    if not d or d.get("n") in (0, None):
        return f"  {label:<26} -"
    return f"  {label:<26} n={d['n']:<5} avg={d['avg']}{unit}  p50={d['p50']}  p90={d['p90']}  p95={d['p95']}  max={d['max']}"


def print_summary(s: dict) -> None:
    print(f"\n=== {s['runs']} turn(s) ===  routes={s.get('routes')}  error_rate={s.get('error_rate')}  ask_rate={s.get('ask_rate')}  rejected={s.get('rejected_before_agent')}")
    if not s["runs"]:
        return
    print("\nLatency (ms)")
    for k, v in s["latency_ms"].items():
        print(_row(k, v))
    t = s["tokens"]
    print(f"\nTokens: total={t['total']} prompt={t['prompt']} completion={t['completion']} reasoning={t['reasoning']} cached={t['cached']}")
    print(_row("tokens / turn", t["per_turn"], ""))
    print(f"\nLLM: {s['llm']['calls']} calls, failover turns={s['llm']['failover_turns']}, forced-tool calls={s['llm']['forced_tool_calls']}")
    print(_row("calls / turn", s["llm"]["per_turn"], ""))
    for name, m in s["llm"]["by_model"].items():
        print(f"  {name}: calls={m['calls']} errors={m['errors']} ({m['error_kinds']}) p50={m['latency_ms']['p50']}ms p95={m['latency_ms']['p95']}ms "
              f"avg_prompt={m['avg_prompt_tokens']} out={m['completion_tokens']} (reasoning {m['reasoning_tokens']}) {m['tokens_per_s']} tok/s  429-wait={m['rate_wait_s']}s finish={m['finish']}")
    for st, v in s["llm"]["by_stage"].items():
        print(f"  stage {st}: calls={v['calls']} tokens={v['tokens']} p50={v['latency_ms']['p50']}ms")
    a = s["agent"]
    print("\nAgent behaviour")
    print(_row("steps / turn", a["steps"], ""))
    print(_row("tool calls / turn", a["tool_calls_per_turn"], ""))
    print("  " + "  ".join(f"{k}={a[k]}" for k in ("valid_call_rate", "invalid_call_rate", "duplicate_call_rate", "clean_run_rate", "replan_rate", "forced_final_rate",
                                                   "no_tool_turn_rate", "retry_rate", "relaxed_constraints_rate", "assumption_rate")))
    print("  steps histogram:", a["steps_histogram"])
    print("\nTools")
    for name, v in s["tools"].items():
        print(f"  {name:<22} calls={v['calls']:<4} ok={v['ok_rate']}  status={v['status']}  p50={v['latency_ms']['p50']}ms p95={v['latency_ms']['p95']}ms" + (f"  errors={v['top_errors']}" if v["top_errors"] else ""))
    print("\nMost common tool sequences (✗ = failed call, + = parallel in one step)")
    for q in s["tool_sequences"]:
        print(f"  {q['count']:>4} x {q['sequence']}")
    print("\nTools by intent:", json.dumps(s["tools_by_intent"], ensure_ascii=False))
    print("Internal services called by tools")
    for name, v in s["backends"].items():
        print(f"  {name:<20} calls={v['calls']:<4} ok={v['ok_rate']} p50={v['latency_ms']['p50']}ms p95={v['latency_ms']['p95']}ms")
    print("\nFeedback:", s["feedback"], " intents:", s["intents"], " languages:", s["languages"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="logs/assistant_metrics.jsonl")
    ap.add_argument("--limit", type=int, default=200)
    ap.add_argument("--last", action="store_true")
    ap.add_argument("--run")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    store = MetricsStore(max_runs=max(a.limit, 1000), file=a.file)
    runs = store.runs(a.limit)
    if a.json:
        print(json.dumps(summarize(runs), indent=2, ensure_ascii=False))
        return
    if a.run:
        r = store.get(a.run)
        print(format_run_trace(r) if r else f"no run {a.run}")
        return
    print_summary(summarize(runs))
    if a.last and runs:
        print("\n" + format_run_trace(runs[-1]))


if __name__ == "__main__":
    main()
