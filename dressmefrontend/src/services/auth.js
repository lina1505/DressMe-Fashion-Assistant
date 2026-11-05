import { api } from './api';

export const registerAccount = ({ name, email, password }) =>
  api('/p1/auth/register', { method: 'POST', json: { name, email, password } });
export const loginAccount = ({ email, password }) =>
  api('/p1/auth/login', { method: 'POST', json: { email, password } });
export const currentUser = () => api('/p1/auth/me');
export const logoutAccount = () => api('/p1/auth/logout', { method: 'POST' });
