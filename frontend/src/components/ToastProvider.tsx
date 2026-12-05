import React, { createContext, useCallback, useContext, useState } from 'react';
import { X, CheckCircle2, AlertTriangle, Info, AlertCircle } from 'lucide-react';

export type ToastTone = 'info' | 'success' | 'warn' | 'error';

interface ToastItem {
  readonly id: number;
  readonly message: string;
  readonly tone: ToastTone;
}

interface ToastContextValue {
  readonly toast: (message: string, tone?: ToastTone) => void;
}

const ToastContext = createContext<ToastContextValue>({ toast: () => {} });

let nextToastId = 1;

export interface ToastProviderProps {
  readonly children: React.ReactNode;
}

export function ToastProvider({ children }: Readonly<ToastProviderProps>) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback(
    (message: string, tone: ToastTone = 'info') => {
      const id = nextToastId++;
      setItems((prev) => [...prev.slice(-3), { id, message, tone }]);
      setTimeout(() => dismiss(id), tone === 'error' ? 5000 : 3400);
    },
    [dismiss],
  );

  return (
    <ToastContext.Provider value={{ toast }}>
      {children}
      <div
        id="toast-root"
        role="status"
        aria-live="polite"
        aria-atomic="false"
        className="fixed bottom-4 right-4 z-[60] flex max-w-sm flex-col gap-2 pointer-events-none"
      >
        {items.map((item) => {
          const Icon =
            item.tone === 'success'
              ? CheckCircle2
              : item.tone === 'warn'
                ? AlertTriangle
                : item.tone === 'error'
                  ? AlertCircle
                  : Info;
          const toneCls =
            item.tone === 'success'
              ? 'border-good/40 bg-surface text-good'
              : item.tone === 'warn'
                ? 'border-warn/40 bg-surface text-warn'
                : item.tone === 'error'
                  ? 'border-danger/40 bg-surface text-danger'
                  : 'border-accent/30 bg-surface text-ink';
          return (
            <div
              key={item.id}
              className={`pointer-events-auto flex items-start gap-2.5 rounded-card border px-3.5 py-2.5 text-xs shadow-drawer transition-all ${toneCls}`}
            >
              <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="flex-1 text-ink leading-relaxed">{item.message}</span>
              <button
                type="button"
                aria-label="关闭提示"
                onClick={() => dismiss(item.id)}
                className="text-ink-3 hover:text-ink"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  return useContext(ToastContext);
}
