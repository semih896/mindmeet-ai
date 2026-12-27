import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { api, clearApiContext, setApiContext } from '../api/client';
import type { Locale } from './i18n';

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_verified: boolean;
  totp_enabled: boolean;
  locale: Locale;
  theme: 'light' | 'dark';
  timezone: string;
  office_hours_start: string;
  office_hours_end: string;
  onboarding_completed: boolean;
}

export interface WorkspaceSummary {
  id: string;
  name: string;
  slug: string;
  kind: 'team' | 'private';
  is_demo: boolean;
  default_timezone?: string;
  hourly_cost_rate?: number | null;
  hourly_cost_currency?: string;
  role: 'owner' | 'admin' | 'editor' | 'reader' | 'guest';
  is_hr_authorized: boolean;
}

export interface AuthState {
  user: UserProfile;
  active_workspace: WorkspaceSummary;
  workspaces: WorkspaceSummary[];
  csrf_token: string;
}

export interface ToastItem {
  id: string;
  title: string;
  kind: 'info' | 'success' | 'warning' | 'error';
  actionLabel?: string;
  onAction?: () => void;
}

interface AppContextValue {
  auth: AuthState | null;
  loading: boolean;
  online: boolean;
  theme: 'light' | 'dark';
  locale: Locale;
  setTheme: (theme: 'light' | 'dark') => void;
  setLocale: (locale: Locale) => void;
  refreshAuth: () => Promise<AuthState | null>;
  applyAuth: (state: AuthState) => void;
  logout: () => Promise<void>;
  switchWorkspace: (workspaceId: string) => Promise<void>;
  notify: (title: string, kind?: ToastItem['kind'], actionLabel?: string, onAction?: () => void) => void;
  toasts: ToastItem[];
  dismissToast: (id: string) => void;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [loading, setLoading] = useState(true);
  const [online, setOnline] = useState(() => (typeof navigator !== 'undefined' ? navigator.onLine : true));
  const [theme, setThemeState] = useState<'light' | 'dark'>(() => {
    const saved = localStorage.getItem('mm_theme');
    return saved === 'dark' ? 'dark' : 'light';
  });
  const [locale, setLocaleState] = useState<Locale>(() => {
    const saved = localStorage.getItem('mm_locale');
    return saved === 'en-US' ? 'en-US' : 'tr-TR';
  });
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('mm_theme', theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = locale.startsWith('en') ? 'en' : 'tr';
    localStorage.setItem('mm_locale', locale);
  }, [locale]);

  useEffect(() => {
    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    return () => {
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, []);

  const applyAuth = useCallback((state: AuthState) => {
    setApiContext(state.csrf_token, state.active_workspace.id);
    setAuth(state);
    if (state.user.theme === 'dark' || state.user.theme === 'light') {
      setThemeState(state.user.theme);
    }
    if (state.user.locale === 'tr-TR' || state.user.locale === 'en-US') {
      setLocaleState(state.user.locale);
    }
  }, []);

  const refreshAuth = useCallback(async () => {
    try {
      const data = await api.get<AuthState>('/api/v1/auth/me');
      applyAuth(data);
      return data;
    } catch {
      clearApiContext();
      setAuth(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, [applyAuth]);

  useEffect(() => {
    refreshAuth();
  }, [refreshAuth]);

  const logout = useCallback(async () => {
    try {
      await api.post('/api/v1/auth/logout');
    } catch {
      // ignore network error on logout
    }
    clearApiContext();
    setAuth(null);
    qc.clear();
  }, [qc]);

  const switchWorkspace = useCallback(
    async (workspaceId: string) => {
      const data = await api.post<AuthState>(`/api/v1/workspaces/${workspaceId}/switch`);
      applyAuth(data);
      qc.clear();
    },
    [applyAuth, qc]
  );

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const notify = useCallback(
    (title: string, kind: ToastItem['kind'] = 'info', actionLabel?: string, onAction?: () => void) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-3), { id, title, kind, actionLabel, onAction }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((item) => item.id !== id));
      }, 5000);
    },
    []
  );

  const value = useMemo<AppContextValue>(
    () => ({
      auth,
      loading,
      online,
      theme,
      locale,
      setTheme: setThemeState,
      setLocale: setLocaleState,
      refreshAuth,
      applyAuth,
      logout,
      switchWorkspace,
      notify,
      toasts,
      dismissToast,
    }),
    [auth, loading, online, theme, locale, refreshAuth, applyAuth, logout, switchWorkspace, notify, toasts, dismissToast]
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useApp must be used within AppProvider');
  return ctx;
}
