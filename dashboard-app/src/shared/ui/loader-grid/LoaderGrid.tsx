import { cn } from '@/shared/lib/utils';

export type LoaderGridSize = 'xs' | 'sm' | 'md' | 'lg';
export type LoaderGridTone = 'default' | 'contrast-light' | 'contrast-dark';

export interface LoaderGridProps {
  label?: string;
  size?: LoaderGridSize;
  className?: string;
  decorative?: boolean;
  tone?: LoaderGridTone;
}

const sizeClasses: Record<LoaderGridSize, string> = {
  xs: 'text-[0.5rem]',
  sm: 'text-sm',
  md: 'text-base',
  lg: 'text-2xl',
};

export function LoaderGrid({ label = 'Loading', size = 'md', className, decorative = false, tone = 'default' }: LoaderGridProps) {
  return (
    <span
      className={cn('loader-grid', `loader-grid--${tone}`, sizeClasses[size], className)}
      role={decorative ? undefined : 'status'}
      aria-label={decorative ? undefined : label}
      aria-hidden={decorative || undefined}
    >
      <span className="loader-grid__spinner" aria-hidden="true">
        <span className="loader-grid__before" />
        <span className="loader-grid__after" />
      </span>
      {!decorative && <span className="sr-only">{label}</span>}
    </span>
  );
}

export default LoaderGrid;
