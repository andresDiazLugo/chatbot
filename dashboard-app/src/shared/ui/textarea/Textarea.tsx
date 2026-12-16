import { forwardRef, useId, type TextareaHTMLAttributes } from 'react';
import { cn } from '@/shared/lib/utils';
import { Label } from '../label';

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  hint?: string;
  error?: string;
  wrapperClassName?: string;
}

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { id: providedId, label, hint, error, className, wrapperClassName, disabled, ...props },
  ref,
) {
  const generatedId = useId();
  const id = providedId ?? generatedId;
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;

  return (
    <div className={cn('grid gap-2', wrapperClassName)}>
      {label && <Label htmlFor={id} required={props.required}>{label}</Label>}
      <textarea
        ref={ref}
        id={id}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : hint ? hintId : undefined}
        disabled={disabled}
        className={cn(
          'min-h-32 w-full resize-y rounded-standard border border-neutral-border bg-neutral-white px-4 py-3 font-sans text-input text-neutral-charcoal outline-none transition-[background-color,border-color,box-shadow,color] duration-150 ease-out-expressive placeholder:text-neutral-medium focus:border-brand-purple focus:ring-4 focus:ring-brand-purple/10 disabled:cursor-not-allowed disabled:opacity-50',
          error && 'border-red-500 focus:border-red-500 focus:ring-red-500/10',
          className,
        )}
        {...props}
      />
      {error ? <p id={errorId} role="alert" className="font-sans text-caption text-red-600">{error}</p> : hint ? <p id={hintId} className="font-sans text-caption text-neutral-dark">{hint}</p> : null}
    </div>
  );
});
