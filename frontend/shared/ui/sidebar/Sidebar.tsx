import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ButtonHTMLAttributes, type CSSProperties, type HTMLAttributes, type ReactNode } from 'react';
import { FiMenu, FiX } from 'react-icons/fi';
import { cn } from '@shared/lib/utils';

type SidebarContextValue = { open: boolean; mobileOpen: boolean; isMobile: boolean; toggle: () => void; setOpen: (open: boolean) => void; setMobileOpen: (open: boolean) => void };
const SidebarContext = createContext<SidebarContextValue | null>(null);

export function useSidebar() {
  const context = useContext(SidebarContext);
  if (!context) throw new Error('useSidebar must be used within a SidebarProvider.');
  return context;
}

export interface SidebarProviderProps extends HTMLAttributes<HTMLDivElement> { defaultOpen?: boolean; open?: boolean; onOpenChange?: (open: boolean) => void; }
export function SidebarProvider({ defaultOpen = true, open: controlledOpen, onOpenChange, className, style, children, ...props }: SidebarProviderProps) {
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [isMobile, setIsMobile] = useState(() => typeof window !== 'undefined' && window.matchMedia('(max-width: 767px)').matches);
  const open = controlledOpen ?? internalOpen;
  const setOpen = useCallback((next: boolean) => { if (controlledOpen === undefined) setInternalOpen(next); onOpenChange?.(next); }, [controlledOpen, onOpenChange]);
  const toggle = useCallback(() => { if (isMobile) setMobileOpen((value) => !value); else setOpen(!open); }, [isMobile, open, setOpen]);
  useEffect(() => { const query = window.matchMedia('(max-width: 767px)'); const onChange = () => setIsMobile(query.matches); query.addEventListener('change', onChange); return () => query.removeEventListener('change', onChange); }, []);
  useEffect(() => { const onKeyDown = (event: KeyboardEvent) => { if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'b') { event.preventDefault(); toggle(); } }; window.addEventListener('keydown', onKeyDown); return () => window.removeEventListener('keydown', onKeyDown); }, [toggle]);
  const value = useMemo(() => ({ open, mobileOpen, isMobile, toggle, setOpen, setMobileOpen }), [open, mobileOpen, isMobile, toggle, setOpen]);
  return <SidebarContext.Provider value={value}><div data-sidebar-wrapper className={cn('group/sidebar-wrapper flex min-h-screen w-full', className)} style={{ '--sidebar-width': '16rem', '--sidebar-width-icon': '3.5rem', ...style } as CSSProperties} {...props}>{children}</div></SidebarContext.Provider>;
}

export interface SidebarProps extends HTMLAttributes<HTMLElement> { side?: 'left' | 'right'; collapsible?: 'offcanvas' | 'icon' | 'none'; }
export function Sidebar({ side = 'left', collapsible = 'offcanvas', className, children, ...props }: SidebarProps) {
  const { open, mobileOpen, isMobile, setMobileOpen } = useSidebar();
  const collapsed = !isMobile && !open;
  if (collapsible === 'none') return <aside data-sidebar data-state="expanded" className={cn('flex h-screen w-[var(--sidebar-width)] shrink-0 flex-col bg-discord-black text-neutral-white', className)} {...props}>{children}</aside>;
  return <><aside data-sidebar data-side={side} data-state={collapsed ? 'collapsed' : 'expanded'} data-collapsible={collapsed ? collapsible : undefined} className={cn('sticky top-0 hidden h-svh max-h-svh shrink-0 self-start flex-col bg-discord-black text-neutral-white transition-[width] duration-200 md:flex', collapsed && collapsible === 'icon' ? 'w-[var(--sidebar-width-icon)]' : collapsed ? 'w-0 overflow-hidden' : 'w-[var(--sidebar-width)]', side === 'right' && 'order-last', className)} {...props}>{children}</aside>{isMobile && mobileOpen && <div className="fixed inset-0 z-modal flex bg-discord-black/60 md:hidden" onClick={() => setMobileOpen(false)}><aside data-sidebar data-mobile className={cn('h-full w-[18rem] bg-discord-black text-neutral-white shadow-elevation-3', side === 'right' && 'ml-auto')} onClick={(event) => event.stopPropagation()}>{children}</aside></div>}</>;
}

export function SidebarTrigger({ className, children, ...props }: ButtonHTMLAttributes<HTMLButtonElement>) { const { isMobile, mobileOpen, open, toggle } = useSidebar(); return <button type="button" aria-label={mobileOpen || open ? 'Cerrar navegacion' : 'Abrir navegacion'} aria-expanded={isMobile ? mobileOpen : open} className={cn('inline-flex size-12 items-center justify-center rounded-icon text-body-emphasis hover:bg-neutral-light/10 focus-visible:ring-4 focus-visible:ring-brand-purple/20', className)} onClick={toggle} {...props}>{children ?? (mobileOpen ? <FiX aria-hidden="true" /> : <FiMenu aria-hidden="true" />)}</button>; }
export function SidebarHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <div className={cn('flex shrink-0 flex-col gap-3 p-4', className)} {...props} />; }
export function SidebarContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <div className={cn('sidebar-scroll flex min-h-0 flex-1 flex-col gap-6 overflow-y-auto p-3', className)} {...props} />; }
export function SidebarFooter({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <div className={cn('mt-auto flex shrink-0 flex-col gap-3 p-4', className)} {...props} />; }
export function SidebarGroup({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <section className={cn('flex flex-col gap-2', className)} {...props} />; }
export function SidebarGroupLabel({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <div className={cn('px-3 text-caption font-semibold text-neutral-medium', className)} {...props} />; }
export function SidebarMenu({ className, ...props }: HTMLAttributes<HTMLUListElement>) { return <ul className={cn('flex flex-col gap-2', className)} {...props} />; }
export function SidebarMenuItem({ className, ...props }: HTMLAttributes<HTMLLIElement>) { return <li className={cn('relative', className)} {...props} />; }
export function SidebarMenuButton({ active = false, className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { active?: boolean }) { return <button type="button" data-active={active || undefined} className={cn('flex min-h-12 w-full items-center gap-3 rounded-standard px-3 text-left text-button text-neutral-white/80 hover:bg-neutral-white/10 hover:text-neutral-white focus-visible:ring-4 focus-visible:ring-brand-purple/30 disabled:pointer-events-none disabled:opacity-50 data-[active=true]:bg-brand-purple data-[active=true]:text-neutral-white [&>svg]:size-5 [&>svg]:shrink-0', className)} {...props} />; }
export function SidebarSeparator({ className, ...props }: HTMLAttributes<HTMLHRElement>) { return <hr className={cn('border-0 border-t border-neutral-white/10', className)} {...props} />; }
export function SidebarInset({ className, ...props }: HTMLAttributes<HTMLDivElement>) { return <div className={cn('min-w-0 flex-1 bg-neutral-light', className)} {...props} />; }

export type SidebarSection = { label?: string; items: Array<{ label: string; icon?: ReactNode; active?: boolean; onClick?: () => void }> };
