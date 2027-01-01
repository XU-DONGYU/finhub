import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, ApiError, ensureCsrf, onUnauthorized, setCsrfToken } from '@/lib/api';
import { setActiveStorageUser } from '@/components/grid/constants';

export interface AuthUser {
  readonly id: number | null;
  readonly username: string;
  readonly display_name: string;
  readonly role: 'root' | 'user';
  readonly is_active: boolean;
  readonly created_at?: string;
  readonly updated_at?: string;
  readonly last_login_at?: string | null;
}

interface AuthContextValue {
  readonly loading: boolean;
  readonly authEnabled: boolean;
  readonly authenticated: boolean;
  readonly user: AuthUser | null;
  readonly isRoot: boolean;
  readonly error: string | null;
  readonly login: (username: string, password: string) => Promise<void>;
  readonly logout: () => Promise<void>;
  readonly refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  loading: true,
  authEnabled: false,
  authenticated: false,
  user: null,
  isRoot: false,
  error: null,
  login: async () => {},
  logout: async () => {},
  refresh: async () => {},
});

function parseUser(raw: unknown): AuthUser | null {
  if (!raw || typeof raw !== 'object') return null;
  const u = raw as Record<string, unknown>;
  const username = typeof u.username === 'string' ? u.username.trim() : '';
  if (!username) return null;
  const role: 'root' | 'user' = u.role === 'root' ? 'root' : 'user';
  return {
    id: typeof u.id === 'number' ? u.id : null,
    username,
    display_name: typeof u.display_name === 'string' && u.display_name.trim() ? u.display_name.trim() : username,
    role,
    is_active: u.is_active !== false,
    ...(typeof u.created_at === 'string' ? { created_at: u.created_at } : {}),
    ...(typeof u.updated_at === 'string' ? { updated_at: u.updated_at } : {}),
    ...(u.last_login_at === null || typeof u.last_login_at === 'string' ? { last_login_at: u.last_login_at } : {}),
  };
}

export interface AuthProviderProps {
  readonly children: React.ReactNode;
}

export function AuthProvider({ children }: Readonly<AuthProviderProps>) {
  const queryClient = useQueryClient();

  const [loading, setLoading] = useState(true);
  const [authEnabled, setAuthEnabled] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setActiveStorageUser(user?.username ?? null);
  }, [user]);

  const applyUnauthenticated = useCallback(() => {
    queryClient.clear();
    setActiveStorageUser(null);
    setAuthenticated(false);
    setUser(null);
  }, [queryClient]);

  useEffect(() => {
    return onUnauthorized(() => {
      applyUnauthenticated();
    });
  }, [applyUnauthenticated]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const { data } = await api.authMe({ timeoutMs: 15000 });
      const payload = data && typeof data === 'object' ? (data as Record<string, unknown>) : {};
      if (typeof payload.csrf_token === 'string' && payload.csrf_token) {
        setCsrfToken(payload.csrf_token);
      }
      const enabled = payload.auth_enabled !== false;
      const nextUser = parseUser(payload.user);
      const isAuthed = enabled ? Boolean(payload.authenticated && nextUser) : true;
      setAuthEnabled(enabled);
      setAuthenticated(isAuthed);
      setUser(nextUser);
      setActiveStorageUser(nextUser?.username ?? null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthEnabled(true);
        applyUnauthenticated();
      } else {
        const msg = err instanceof ApiError ? err.message : '无法连接到认证服务，请稍后重试';
        setError(msg);
        setAuthEnabled(true);
        setAuthenticated(false);
        setUser(null);
      }
    } finally {
      setLoading(false);
    }
  }, [applyUnauthenticated]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const login = useCallback(
    async (username: string, password: string) => {
      await ensureCsrf();
      const { data } = await api.authLogin({ username, password }, { timeoutMs: 15000 });
      const payload = data && typeof data === 'object' ? (data as Record<string, unknown>) : {};
      if (typeof payload.csrf_token === 'string' && payload.csrf_token) {
        setCsrfToken(payload.csrf_token);
      }
      const nextUser = parseUser(payload.user);
      queryClient.clear();
      setActiveStorageUser(nextUser?.username ?? null);
      setAuthEnabled(true);
      setUser(nextUser);
      setAuthenticated(Boolean(nextUser));
      setError(null);
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await ensureCsrf();
      await api.authLogout({ timeoutMs: 15000 });
    } catch {
      // ignore transient network error on logout
    } finally {
      queryClient.clear();
      setActiveStorageUser(null);
      setAuthenticated(false);
      setUser(null);
      setError(null);
    }
  }, [queryClient]);

  const isRoot = Boolean(user?.role === 'root') || !authEnabled;

  const value = useMemo<AuthContextValue>(
    () => ({
      loading,
      authEnabled,
      authenticated,
      user,
      isRoot,
      error,
      login,
      logout,
      refresh,
    }),
    [loading, authEnabled, authenticated, user, isRoot, error, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}
