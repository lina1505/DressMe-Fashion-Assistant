// Agent / LLM / tool metrics (dev dashboard) and answer feedback.
//   GET /api/chat/metrics/summary?limit=  GET /api/chat/metrics/runs?limit=  GET /api/chat/metrics/runs/{request_id}
//   POST /api/chat/feedback {request_id, rating: 'up'|'down'}
// The metrics routes answer 404 unless the user is allow-listed (ASSISTANT_METRICS_USER_IDS) or ASSISTANT_METRICS_OPEN=1 on the server.
async function get(path) {
  const response = await fetch(`/api/chat/${path}`, { credentials: 'same-origin' });
  if (response.status === 404) throw Object.assign(new Error('restricted'), { status: 404 });
  if (!response.ok) throw Object.assign(new Error(`Request failed (${response.status})`), { status: response.status });
  return response.json();
}

export const fetchSummary = (limit = 200) => get(`metrics/summary?limit=${limit}`);
export const fetchRuns = (limit = 50) => get(`metrics/runs?limit=${limit}`);
export const fetchRun = id => get(`metrics/runs/${encodeURIComponent(id)}`);

export async function sendFeedback(requestId, rating) {
  try {
    const response = await fetch('/api/chat/feedback', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ request_id: requestId, rating }) });
    return response.ok;
  } catch { return false; }
}
