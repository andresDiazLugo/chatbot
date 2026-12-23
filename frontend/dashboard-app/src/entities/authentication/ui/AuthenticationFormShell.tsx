import type { PropsWithChildren, ReactNode } from 'react';

interface AuthenticationFormShellProps extends PropsWithChildren {
  title: string;
  description: string;
  footer: ReactNode;
}

export function AuthenticationFormShell({
  title,
  description,
  footer,
  children,
}: AuthenticationFormShellProps) {
  return (
    <section className="auth-card-fill auth-card-enter relative z-10 w-full max-w-lg rounded-extra border border-white/15 bg-surface-dark/95 p-6 shadow-elevation-3 backdrop-blur-xl sm:p-10">
      <div className="relative z-[1]">
        <div className="auth-stagger auth-stagger-brand mb-10 flex items-center gap-3">
          <div className="flex items-center gap-3">
            <div className="grid size-10 place-items-center rounded-standard bg-brand-purple font-display text-lg font-bold text-neutral-white shadow-elevation-2">
              M
            </div>
            <span className="font-display text-lg font-bold tracking-tight text-neutral-white">
              MicroHub
            </span>
          </div>
        </div>
        <h1 className="auth-stagger auth-stagger-heading font-display-nord text-3xl font-bold tracking-tight text-neutral-white [text-wrap:balance] sm:text-4xl">
          {title}
        </h1>
        <p className="auth-stagger auth-stagger-description mt-3 max-w-[32ch] font-sans text-body text-white/70 [text-wrap:pretty]">
          {description}
        </p>
        <div className="auth-stagger auth-stagger-content mt-9">{children}</div>
        <div className="auth-stagger auth-stagger-footer mt-9 border-t border-white/10 pt-6 text-center font-sans text-caption text-white/70">
          {footer}
        </div>
      </div>
    </section>
  );
}
