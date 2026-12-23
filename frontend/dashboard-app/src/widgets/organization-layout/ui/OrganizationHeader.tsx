import { FiChevronLeft, FiChevronRight, FiMenu } from 'react-icons/fi';
import { SidebarTrigger, useSidebar } from '@shared/ui/sidebar';

export function OrganizationHeader() {
  const { isMobile, mobileOpen, open } = useSidebar();
  const navigationOpen = isMobile ? mobileOpen : open;

  return (
    <header className="flex min-h-16 items-center gap-4 border-b border-neutral-border bg-neutral-white px-4 sm:px-6 lg:px-10">
      <SidebarTrigger
        className="size-10 rounded-standard border border-neutral-border text-discord-black shadow-sm transition-colors hover:bg-neutral-light focus-visible:ring-2 focus-visible:ring-brand-purple/40"
        title={navigationOpen ? 'Minimizar navegación' : 'Mostrar navegación'}
      >
        {isMobile ? (
          <FiMenu aria-hidden="true" />
        ) : navigationOpen ? (
          <FiChevronLeft aria-hidden="true" />
        ) : (
          <FiChevronRight aria-hidden="true" />
        )}
      </SidebarTrigger>
      <div className="min-w-0">
        <p className="font-sans text-caption text-neutral-dark">Espacio de trabajo</p>
        <p className="truncate font-body text-button font-semibold text-discord-black">
          Mi organizacion
        </p>
      </div>
    </header>
  );
}
