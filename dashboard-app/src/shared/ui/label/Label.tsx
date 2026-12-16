import { forwardRef, type LabelHTMLAttributes } from 'react';
import { cn } from '@/shared/lib/utils';

export type LabelVariant = 'default' | 'muted' | 'required' | 'error' | 'overline';
export type LabelSize = 'sm' | 'md' | 'lg';

export interface LabelProps extends LabelHTMLAttributes<HTMLLabelElement> {
  variant?: LabelVariant;
  labelSize?: LabelSize;
  required?: boolean;
}

const variantClasses: Record<LabelVariant, string> = {
  default: 'text-neutral-charcoal',
  muted: 'text-neutral-dark',
  required: 'text-neutral-charcoal',
  error: 'text-red-600',
  overline: 'text-neutral-dark uppercase tracking-[0.08em]',
};

const sizeClasses: Record<LabelSize, string> = {
  sm: 'text-caption',
  md: 'text-heading-ui',
  lg: 'text-button',
};

export const Label = forwardRef<HTMLLabelElement, LabelProps>(function Label(
  { className, children, variant = 'default', labelSize = 'md', required, ...props },
  ref,
) {
  return (
    <label
      ref={ref}
      className={cn('font-sans font-semibold', variantClasses[variant], sizeClasses[labelSize], className)}
      {...props}
    >
      {children}
      {required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
      {required && <span className="sr-only"> (required)</span>}
    </label>
  );
});
