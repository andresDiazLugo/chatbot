import { forwardRef, useId, type InputHTMLAttributes } from 'react';
import { cn } from '@/shared/lib/utils';
import { Label } from '../label';

type InputVariant = 'default' | 'filled' | 'ghost';
type InputSize = 'sm' | 'md' | 'lg';

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'size'> {
  label?: string;
  hint?: string;
  error?: string;
  variant?: InputVariant;
  inputSize?: InputSize;
  wrapperClassName?: string;
}

const variantClasses: Record<InputVariant, string> = {
  default: 'border-neutral-border bg-neutral-white focus:border-brand-purple',
  filled: 'border-transparent bg-neutral-light focus:border-brand-purple focus:bg-neutral-white',
  ghost: 'border-transparent border-b-neutral-border bg-transparent rounded-sharp focus:border-brand-purple',
};

const sizeClasses: Record<InputSize, string> = {
  sm: 'min-h-10 px-3 text-input',
  md: 'min-h-11 px-4 text-input',
  lg: 'min-h-14 px-4 text-body',
};

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  {
    id: providedId,
    label,
    hint,
    error,
    variant = 'default',
    inputSize = 'md',
    className,
    wrapperClassName,
    disabled,
    required,
    ...props
  },
  ref,
) {
  const generatedId = useId();
  const id = providedId ?? generatedId;
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const describedBy = error ? errorId : hint ? hintId : undefined;

  return (
    <div className={cn('grid gap-2', wrapperClassName)}>
      {label && (
        <Label htmlFor={id} required={required}>{label}</Label>
      )}
      <input
        ref={ref}
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={describedBy}
        disabled={disabled}
        required={required}
        className={cn(
          'w-full rounded-standard border font-sans text-neutral-charcoal outline-none transition-[background-color,border-color,box-shadow,color] duration-150 ease-out-expressive placeholder:text-neutral-medium focus:ring-4 focus:ring-brand-purple/10 disabled:cursor-not-allowed disabled:opacity-50',
          variantClasses[variant],
          sizeClasses[inputSize],
          error && 'border-red-500 focus:border-red-500 focus:ring-red-500/10',
          className,
        )}
        {...props}
      />
      {error ? (
        <p id={errorId} role="alert" className="font-sans text-caption text-red-600">
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="font-sans text-caption text-neutral-dark">
          {hint}
        </p>
      ) : null}
    </div>
  );
});
