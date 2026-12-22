import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { cn } from '@shared/lib/utils';
import { LoaderGrid } from '../loader-grid';

type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
type ButtonSize = 'sm' | 'md' | 'lg' | 'icon';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
}

const variantClasses: Record<ButtonVariant, string> = {
  primary: 'bg-brand-purple !text-neutral-white hover:bg-brand-purple-hover active:bg-brand-purple-active',
  secondary: 'bg-accent-green text-discord-black hover:bg-accent-green-hover active:bg-accent-green-active',
  outline: 'border border-brand-purple bg-transparent text-brand-purple hover:bg-brand-purple/10',
  ghost: 'bg-transparent text-neutral-charcoal hover:bg-neutral-light hover:text-brand-purple',
  danger: 'bg-red-600 text-neutral-white hover:bg-red-700 active:bg-red-800',
};

const sizeClasses: Record<ButtonSize, string> = {
  sm: 'min-h-10 rounded-subtle px-3 text-button-sm',
  md: 'min-h-12 rounded-standard px-6 text-button',
  lg: 'min-h-16 rounded-standard px-8 text-body-lg',
  icon: 'size-12 rounded-icon text-button',
};

const loaderTone: Record<ButtonVariant, 'contrast-light' | 'contrast-dark'> = {
  primary: 'contrast-light',
  secondary: 'contrast-dark',
  outline: 'contrast-dark',
  ghost: 'contrast-dark',
  danger: 'contrast-light',
};

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant = 'primary', size = 'md', type = 'button', loading = false, disabled, children, ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading}
      className={cn(
        'inline-flex items-center justify-center gap-2 font-body font-medium shadow-elevation-2 transition-[background-color,border-color,color,box-shadow,transform] duration-150 ease-out-expressive focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-brand-purple/20 active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100 [&>svg]:block [&>svg]:shrink-0',
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      {...props}
    >
      {children}
      {loading && <LoaderGrid size="xs" tone={loaderTone[variant]} decorative className="text-current" />}
    </button>
  );
});
