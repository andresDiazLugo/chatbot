import * as ToastPrimitive from '@radix-ui/react-toast';
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { cn } from '@shared/lib/utils';

export type ToastVariant = 'default' | 'success' | 'warning' | 'error';

type ToastItem = {
  id: string;
  title: string;
  description?: string;
  variant: ToastVariant;
};

type ToastContextValue = { toast: (toast: Omit<ToastItem, 'id'>) => void };
const ToastContext = createContext<ToastContextValue | null>(null);

const variantClasses: Record<ToastVariant, string> = {
  default: 'border-neutral-border bg-neutral-white text-discord-black',
  success: 'border-accent-green bg-neutral-white text-discord-black',
  warning: 'border-amber-400 bg-amber-50 text-amber-950',
  error: 'border-red-500 bg-red-50 text-red-950',
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const toast = useCallback((item: Omit<ToastItem, 'id'>) => {
    setItems((current) => [...current, { ...item, id: crypto.randomUUID() }]);
  }, []);
  const value = useMemo(() => ({ toast }), [toast]);

  return (
    <ToastContext.Provider value={value}>
      <ToastPrimitive.Provider swipeDirection="right">
        {children}
        {items.map((item) => (
          <ToastPrimitive.Root
            key={item.id}
            defaultOpen
            duration={4500}
            className={cn(
              'toast-surface group flex w-full items-start gap-4 rounded-standard border p-4 shadow-elevation-3 sm:max-w-md',
              variantClasses[item.variant],
            )}
            onOpenChange={(open) => {
              if (!open) setItems((current) => current.filter((toast) => toast.id !== item.id));
            }}
          >
            <div className="grid flex-1 gap-1">
              <ToastPrimitive.Title className="font-body text-heading-ui font-bold">
                {item.title}
              </ToastPrimitive.Title>
              {item.description && (
                <ToastPrimitive.Description className="font-sans text-caption opacity-80">
                  {item.description}
                </ToastPrimitive.Description>
              )}
            </div>
            <ToastPrimitive.Close
              className="rounded-subtle px-2 py-1 font-sans text-caption opacity-60 hover:opacity-100"
              aria-label="Close notification"
            >
              ×
            </ToastPrimitive.Close>
          </ToastPrimitive.Root>
        ))}
        <ToastPrimitive.Viewport className="fixed right-4 top-4 z-toast flex w-[calc(100%-2rem)] max-w-md flex-col gap-3 outline-none" />
      </ToastPrimitive.Provider>
    </ToastContext.Provider>
  );
}

// The hook intentionally shares the provider context from this app-level module.
// eslint-disable-next-line react-refresh/only-export-components
export function useToast() {
  const context = useContext(ToastContext);
  if (!context) throw new Error('useToast must be used inside ToastProvider');
  return context;
}
