import {
  FiBarChart2,
  FiBookOpen,
  FiBox,
  FiCalendar,
  FiCpu,
  FiDollarSign,
  FiGrid,
  FiLogOut,
  FiMessageCircle,
  FiSettings,
  FiUsers,
} from 'react-icons/fi';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarSeparator,
  useSidebar,
} from '@shared/ui/sidebar';
import { routes } from '@shared/config/routes';
import { OrganizationHeader } from './OrganizationHeader';

type NavigationItem = { label: string; path: string; icon: typeof FiGrid; disabled?: boolean };
type NavigationGroup = { label: string; subLabel?: string; items: NavigationItem[] };

const navigationGroups: NavigationGroup[] = [
  {
    label: 'Principal',
    items: [
      { label: 'Resumen', path: routes.summary, icon: FiGrid },
      { label: 'Mi chatbot', path: '#chatbot', icon: FiCpu, disabled: true },
      { label: 'Conversaciones', path: '#conversations', icon: FiMessageCircle, disabled: true },
      { label: 'Contactos', path: '#contacts', icon: FiUsers, disabled: true },
      { label: 'Analiticas', path: '#analytics', icon: FiBarChart2, disabled: true },
    ],
  },
  {
    label: 'Operacion',
    subLabel: 'MiniApps',
    items: [
      { label: 'Citas', path: '#appointments', icon: FiCalendar, disabled: true },
      { label: 'Finanzas', path: '#finance', icon: FiDollarSign, disabled: true },
      { label: 'Productos', path: routes.products, icon: FiBox },
      { label: 'Conocimiento', path: '#knowledge', icon: FiBookOpen, disabled: true },
    ],
  },
  {
    label: 'Configuracion',
    items: [
      { label: 'Equipo', path: '#team', icon: FiUsers, disabled: true },
      { label: 'Configuracion', path: '#settings', icon: FiSettings, disabled: true },
    ],
  },
];

function OrganizationLayoutContent() {
  const location = useLocation();
  const navigate = useNavigate();
  const { setMobileOpen } = useSidebar();

  return (
    <>
      <Sidebar aria-label="Navegacion de la organizacion">
        <SidebarHeader>
          <div className="flex min-h-12 items-center gap-3 rounded-standard px-3">
            <div
              className="grid size-10 shrink-0 place-items-center rounded-icon bg-brand-purple font-display text-body-emphasis font-bold text-neutral-white"
              aria-hidden="true"
            >
              M
            </div>
            <div className="min-w-0">
              <p className="truncate font-body text-button font-semibold text-neutral-white">
                MicroHub
              </p>
              <p className="truncate font-sans text-caption text-neutral-medium">
                Panel de organizacion
              </p>
            </div>
          </div>
        </SidebarHeader>
        <SidebarSeparator className="mx-4" />
        <SidebarContent>
          {navigationGroups.map((group) => (
            <SidebarGroup key={group.label}>
              <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
              {group.subLabel && (
                <p className="px-3 pt-1 text-caption text-neutral-medium/80">{group.subLabel}</p>
              )}
              <SidebarMenu>
                {group.items.map(({ label, path, icon: Icon, disabled }) => {
                  const active = !disabled && location.pathname === path;
                  return (
                    <SidebarMenuItem key={label}>
                      <SidebarMenuButton
                        active={active}
                        disabled={disabled}
                        aria-current={active ? 'page' : undefined}
                        title={disabled ? `${label} estara disponible proximamente` : undefined}
                        onClick={() => {
                          if (!disabled && path.startsWith('/')) {
                            navigate(path);
                            setMobileOpen(false);
                          }
                        }}
                      >
                        <Icon aria-hidden="true" />
                        <span>{label}</span>
                        {disabled && (
                          <span className="ml-auto rounded-subtle bg-neutral-white/10 px-2 py-1 text-[10px] font-medium text-neutral-medium">
                            Pronto
                          </span>
                        )}
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  );
                })}
              </SidebarMenu>
            </SidebarGroup>
          ))}
        </SidebarContent>
        <SidebarFooter>
          <SidebarSeparator />
          <div className="flex items-center gap-3 rounded-standard px-3 py-2">
            <div
              className="grid size-10 shrink-0 place-items-center rounded-full bg-accent-cyan font-body text-button font-semibold text-discord-black"
              aria-hidden="true"
            >
              OR
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate font-body text-button font-semibold text-neutral-white">
                Organizador
              </p>
              <p className="truncate font-sans text-caption text-neutral-medium">
                Maqueta de sesion
              </p>
            </div>
            <button
              type="button"
              className="grid size-10 place-items-center rounded-icon text-neutral-medium hover:bg-neutral-white/10 hover:text-neutral-white"
              aria-label="Cerrar sesion (proximamente)"
              disabled
            >
              <FiLogOut aria-hidden="true" />
            </button>
          </div>
        </SidebarFooter>
      </Sidebar>
      <SidebarInset>
        <OrganizationHeader />
        <Outlet />
      </SidebarInset>
    </>
  );
}

export function OrganizationLayout() {
  return (
    <SidebarProvider>
      <OrganizationLayoutContent />
    </SidebarProvider>
  );
}
