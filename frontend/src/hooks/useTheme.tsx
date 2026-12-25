import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

export type ThemeMode = 'light' | 'dark' | 'system';

interface ThemeContextValue {
  readonly mode: ThemeMode;
  readonly resolvedDark: boolean;
  readonly setMode: (next: ThemeMode) => void;
  readonly toggleTheme: () => void;
}

const STORAGE_KEY = 'finhub.theme.v1';
const LIGHT_BG = '#F6F7F9';
const DARK_BG = '#0D1117';

const useIsoLayoutEffect = typeof window !== 'undefined' ? useLayoutEffect : useEffect;

const ThemeContext = createContext<ThemeContextValue>({
  mode: 'system',
  resolvedDark: false,
  setMode: () => {},
  toggleTheme: () => {},
});

function readStoredMode(): ThemeMode {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw === 'dark' || raw === 'light' || raw === 'system') return raw;
  } catch {
    // ignore storage errors
  }
  return 'system';
}

function prefersSystemDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia('(prefers-color-scheme: dark)').matches;
}

export function applyThemeToDocument(resolvedDark: boolean): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  root.classList.toggle('dark', resolvedDark);
  root.classList.toggle('light', !resolvedDark);
  root.dataset.theme = resolvedDark ? 'dark' : 'light';

  root.style.colorScheme = resolvedDark ? 'dark' : 'light';
  if (!resolvedDark) {
    // Opt out of mobile browser auto-dark / force-dark inversion; unsupported browsers keep 'light'
    root.style.colorScheme = 'only light';
  }

  let colorSchemeMeta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (!colorSchemeMeta && document.head) {
    colorSchemeMeta = document.createElement('meta');
    colorSchemeMeta.name = 'color-scheme';
    document.head.appendChild(colorSchemeMeta);
  }
  if (colorSchemeMeta) {
    colorSchemeMeta.content = resolvedDark ? 'dark' : 'only light';
  }

  const themeColorMetas = Array.from(document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]'));
  const targetColor = resolvedDark ? DARK_BG : LIGHT_BG;
  if (themeColorMetas.length > 0) {
    const primary = themeColorMetas[0];
    primary.removeAttribute('media');
    primary.content = targetColor;
    for (let i = 1; i < themeColorMetas.length; i += 1) {
      themeColorMetas[i].remove();
    }
  } else if (document.head) {
    const meta = document.createElement('meta');
    meta.name = 'theme-color';
    meta.content = targetColor;
    document.head.appendChild(meta);
  }
}

export interface ThemeProviderProps {
  readonly children: React.ReactNode;
}

export function ThemeProvider({ children }: Readonly<ThemeProviderProps>) {
  const [mode, setModeState] = useState<ThemeMode>(readStoredMode);
  const [systemDark, setSystemDark] = useState<boolean>(prefersSystemDark);
  const modeRef = useRef<ThemeMode>(mode);
  modeRef.current = mode;

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const syncSystem = () => setSystemDark(prefersSystemDark());
    const onChange = (e: MediaQueryListEvent) => setSystemDark(e.matches);

    if (typeof mq.addEventListener === 'function') {
      mq.addEventListener('change', onChange);
    } else if (typeof mq.addListener === 'function') {
      mq.addListener(onChange);
    }

    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') syncSystem();
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === null || e.key === STORAGE_KEY) {
        const next = readStoredMode();
        modeRef.current = next;
        setModeState(next);
      }
    };

    window.addEventListener('pageshow', syncSystem);
    document.addEventListener('visibilitychange', onVisibilityChange);
    window.addEventListener('storage', onStorage);

    return () => {
      if (typeof mq.removeEventListener === 'function') {
        mq.removeEventListener('change', onChange);
      } else if (typeof mq.removeListener === 'function') {
        mq.removeListener(onChange);
      }
      window.removeEventListener('pageshow', syncSystem);
      document.removeEventListener('visibilitychange', onVisibilityChange);
      window.removeEventListener('storage', onStorage);
    };
  }, []);

  const resolvedDark = mode === 'dark' || (mode === 'system' && systemDark);

  useIsoLayoutEffect(() => {
    applyThemeToDocument(resolvedDark);
  }, [resolvedDark]);

  const setMode = useCallback((next: ThemeMode) => {
    modeRef.current = next;
    setModeState(next);
    try {
      if (next === 'system') {
        localStorage.removeItem(STORAGE_KEY);
      } else {
        localStorage.setItem(STORAGE_KEY, next);
      }
    } catch {
      // ignore
    }
  }, []);

  const toggleTheme = useCallback(() => {
    const freshSystemDark = prefersSystemDark();
    setSystemDark(freshSystemDark);
    const currentMode = modeRef.current;
    const currentlyDark = currentMode === 'dark' || (currentMode === 'system' && freshSystemDark);
    const target: 'light' | 'dark' = currentlyDark ? 'light' : 'dark';
    const systemScheme: 'light' | 'dark' = freshSystemDark ? 'dark' : 'light';
    setMode(target === systemScheme ? 'system' : target);
  }, [setMode]);

  const value = useMemo<ThemeContextValue>(
    () => ({ mode, resolvedDark, setMode, toggleTheme }),
    [mode, resolvedDark, setMode, toggleTheme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  return useContext(ThemeContext);
}
