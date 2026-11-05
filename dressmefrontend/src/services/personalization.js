import { api } from './api';

const PREFIX = '/p1/personalization';
export const fetchQuizDefinition = () => api(`${PREFIX}/quiz-definition`);
export const fetchQuiz = () => api(`${PREFIX}/quiz`);
export const saveQuiz = answers => api(`${PREFIX}/quiz`, { method: 'PUT', json: answers });
export const fetchStyleProfile = () => api(`${PREFIX}/profile`);
export const fetchBudget = month => api(`${PREFIX}/budget${month ? `?month=${encodeURIComponent(month)}` : ''}`);
export const saveBudget = (monthly_budget_tnd, month) => api(`${PREFIX}/budget`, { method: 'PUT', json: { monthly_budget_tnd, month } });
export const fetchBudgetHistory = (months = 6) => api(`${PREFIX}/budget/history?months=${months}`);
export const fetchPurchases = month => api(`${PREFIX}/purchases${month ? `?month=${encodeURIComponent(month)}` : ''}`);
export const addPurchase = data => api(`${PREFIX}/purchases`, { method: 'POST', json: data });
export const updatePurchase = (id, data) => api(`${PREFIX}/purchases/${id}`, { method: 'PATCH', json: data });
export const removePurchase = id => api(`${PREFIX}/purchases/${id}`, { method: 'DELETE' });
export const checkAffordability = (price_tnd, month) => api(`${PREFIX}/budget/check?price_tnd=${encodeURIComponent(price_tnd)}${month ? `&month=${encodeURIComponent(month)}` : ''}`);

export const explainBudget = (price_tnd, month) => api(`${PREFIX}/budget/explain?price_tnd=${encodeURIComponent(price_tnd)}${month ? `&month=${encodeURIComponent(month)}` : ''}`);
export const fetchStyleMatches = top_k => api(`${PREFIX}/style-match${top_k ? `?top_k=${encodeURIComponent(top_k)}` : ''}`);
