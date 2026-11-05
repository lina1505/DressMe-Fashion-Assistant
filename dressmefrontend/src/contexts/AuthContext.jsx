import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { currentUser, loginAccount, logoutAccount, registerAccount } from '../services/auth';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [startupError, setStartupError] = useState('');

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const account = await currentUser();
      setUser(account);
      setStartupError('');
      return account;
    } catch (error) {
      setUser(null);
      // A 401 is a normal signed-out user; network / database errors are not.
      setStartupError(error.status === 401 ? '' : error.message);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  const signIn = useCallback(async (data) => {
    const account = await loginAccount(data);
    setUser(account);
    setStartupError('');
    return account;
  }, []);

  const signUp = useCallback(async (data) => {
    const account = await registerAccount(data);
    setUser(account);
    setStartupError('');
    return account;
  }, []);

  const signOut = useCallback(async () => {
    await logoutAccount();
    setUser(null);
    setStartupError('');
  }, []);

  const value = useMemo(() => ({ user, loading, startupError, signIn, signUp, signOut, refresh }),
    [user, loading, startupError, signIn, signUp, signOut, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be inside AuthProvider');
  return ctx;
}
