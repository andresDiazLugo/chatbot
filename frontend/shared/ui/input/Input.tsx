import { forwardRef, useId, useState, type InputHTMLAttributes } from 'react';
import { FiEye, FiEyeOff } from 'react-icons/fi';
import type { IconType } from 'react-icons';
import { cn } from '@shared/lib/utils';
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
  icon?: IconType;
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
    icon: Icon,
    type = 'text',
    ...props
  },
  ref,
) {
  const [isPasswordVisible, setIsPasswordVisible] = useState(false);
  const isPassword = type === 'password';
  const inputType = isPassword && isPasswordVisible ? 'text' : type;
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
      <div className="relative">
        {Icon && <Icon aria-hidden="true" className="pointer-events-none absolute left-4 top-1/2 size-4 -translate-y-1/2 text-neutral-medium" />}
        <input
        ref={ref}
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={describedBy}
        disabled={disabled}
        required={required}
        type={inputType}
        className={cn(
          'w-full rounded-standard border font-sans text-neutral-charcoal outline-none transition-[background-color,border-color,box-shadow,color] duration-150 ease-out-expressive placeholder:text-neutral-medium focus:ring-4 focus:ring-brand-purple/10 disabled:cursor-not-allowed disabled:opacity-50',
          variantClasses[variant],
          sizeClasses[inputSize],
          Icon && 'pl-11',
          isPassword && 'pr-11',
          error && '!border-red-500 focus:!border-red-500 focus:ring-red-500/10',
          className,
        )}
        {...props}
        />
        {isPassword && (
          <button
            type="button"
            className="auth-password-toggle absolute right-3 top-1/2 grid size-8 -translate-y-1/2 place-items-center rounded-subtle text-neutral-medium hover:bg-neutral-light hover:text-neutral-charcoal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-purple"
            onClick={() => setIsPasswordVisible((visible) => !visible)}
            aria-label={isPasswordVisible ? 'Ocultar contraseña' : 'Mostrar contraseña'}
            aria-pressed={isPasswordVisible}
          >
            {isPasswordVisible ? <FiEyeOff aria-hidden="true" /> : <FiEye aria-hidden="true" />}
          </button>
        )}
      </div>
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
