import { forwardRef, type HTMLAttributes } from 'react';
import { cn } from '@/shared/lib/utils';

export type CardVariant = 'default' | 'dark' | 'feature' | 'flat' | 'outline';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: CardVariant;
}

const variantClasses: Record<CardVariant, string> = {
  default: 'border-neutral-border bg-neutral-white shadow-elevation-1',
  dark: 'border-surface-dark-tertiary bg-surface-dark text-neutral-white shadow-elevation-3',
  feature: 'border-transparent bg-surface-dark-secondary text-neutral-white shadow-elevation-1 hover:bg-surface-dark-tertiary',
  flat: 'border-transparent bg-transparent shadow-none',
  outline: 'border-2 border-brand-purple bg-neutral-white shadow-none',
};

export const Card = forwardRef<HTMLDivElement, CardProps>(function Card(
  { className, variant = 'default', ...props },
  ref,
) {
  return <div ref={ref} className={cn('rounded-very text-discord-black transition-[background-color,border-color,box-shadow] duration-200 ease-out-expressive', variantClasses[variant], className)} {...props} />;
});

export const CardHeader = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(function CardHeader(
  { className, ...props },
  ref,
) {
  return <div ref={ref} className={cn('flex flex-col gap-2 p-6 sm:p-8', className)} {...props} />;
});

export const CardTitle = forwardRef<HTMLHeadingElement, HTMLAttributes<HTMLHeadingElement>>(function CardTitle(
  { className, ...props },
  ref,
) {
  return <h3 ref={ref} className={cn('font-body text-heading-2-md font-bold', className)} {...props} />;
});

export const CardDescription = forwardRef<HTMLParagraphElement, HTMLAttributes<HTMLParagraphElement>>(function CardDescription(
  { className, ...props },
  ref,
) {
  return <p ref={ref} className={cn('font-sans text-body text-neutral-dark', className)} {...props} />;
});

export const CardContent = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(function CardContent(
  { className, ...props },
  ref,
) {
  return <div ref={ref} className={cn('px-6 pb-6 sm:px-8 sm:pb-8', className)} {...props} />;
});

export const CardFooter = forwardRef<HTMLDivElement, HTMLAttributes<HTMLDivElement>>(function CardFooter(
  { className, ...props },
  ref,
) {
  return <div ref={ref} className={cn('flex items-center gap-3 border-t border-neutral-border px-6 py-5 sm:px-8', className)} {...props} />;
});
