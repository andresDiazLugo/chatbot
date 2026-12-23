import { FiArrowRight, FiCheckCircle, FiSettings } from 'react-icons/fi';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@shared/ui/card';
import { routes } from '@shared/config/routes';
import { recentActivity, summaryMetrics } from '../model/summaryData';

export function SummaryPage() {
  return (
    <main className="min-h-screen bg-neutral-light px-4 py-8 text-discord-black sm:px-6 lg:px-10">
      <div className="mx-auto max-w-large-desktop">
        <header className="mb-8 flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="mb-3 font-sans text-heading-ui font-semibold uppercase tracking-[0.08em] text-neutral-dark">
              Dashboard de organización
            </p>
            <h1 className="font-display-nord text-heading-2-lg font-bold sm:text-heading-1-lg">
              Resumen
            </h1>
            <p className="mt-3 font-sans text-body text-neutral-dark">
              Aquí tienes una vista general de tu organización.
            </p>
          </div>
          <button
            type="button"
            className="inline-flex min-h-12 items-center justify-center gap-2 rounded-standard bg-brand-purple px-5 py-3 font-body text-button font-medium text-neutral-white hover:bg-brand-purple-hover"
          >
            <FiSettings aria-hidden="true" />
            Configurar asistente
          </button>
        </header>
        <section
          aria-label="Métricas principales"
          className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
        >
          {summaryMetrics.map(({ label, value, change, icon: Icon }) => (
            <Card key={label} className="rounded-standard">
              <CardContent className="flex items-start justify-between gap-4 pt-6">
                <div>
                  <p className="font-sans text-caption text-neutral-dark">{label}</p>
                  <p className="mt-2 font-display text-heading-1-md font-bold">{value}</p>
                  <p className="mt-2 font-sans text-caption text-accent-green">{change} este mes</p>
                </div>
                <div className="grid size-11 place-items-center rounded-icon bg-brand-purple/10 text-brand-purple">
                  <Icon aria-hidden="true" />
                </div>
              </CardContent>
            </Card>
          ))}
        </section>
        <section className="mb-6 grid gap-6 lg:grid-cols-[1.35fr_0.65fr]">
          <Card className="rounded-standard border-brand-purple bg-brand-purple text-neutral-white">
            <CardHeader>
              <CardTitle className="text-neutral-white">Asistente activo</CardTitle>
              <CardDescription className="text-neutral-white/75">
                Tu asistente está listo para atender a tus clientes.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <div className="flex items-center gap-2 border-t border-neutral-white/20 pt-4">
                <FiCheckCircle className="text-accent-green" aria-hidden="true" />
                Web conectado
              </div>
            </CardContent>
          </Card>
          <Card className="rounded-standard">
            <CardHeader>
              <CardTitle>Accesos rápidos</CardTitle>
              <CardDescription>Continúa con las tareas más comunes.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <a
                href={routes.products}
                className="flex justify-between rounded-subtle border border-neutral-border px-4 py-3 font-body text-button font-medium hover:border-brand-purple"
              >
                Agregar producto <FiArrowRight />
              </a>
              <button
                type="button"
                className="flex justify-between rounded-subtle border border-neutral-border px-4 py-3 text-left font-body text-button font-medium hover:border-brand-purple"
              >
                Revisar conversaciones <FiArrowRight />
              </button>
            </CardContent>
          </Card>
        </section>
        <Card className="rounded-standard">
          <CardHeader>
            <CardTitle>Actividad reciente</CardTitle>
            <CardDescription>Últimos movimientos de tu organización.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-1">
            {recentActivity.map(([title, detail, Icon]) => (
              <div
                key={title}
                className="flex items-center gap-4 rounded-subtle px-3 py-3 hover:bg-neutral-light"
              >
                <div className="grid size-10 place-items-center rounded-icon bg-neutral-light text-brand-purple">
                  <Icon aria-hidden="true" />
                </div>
                <div>
                  <p className="font-body text-button font-medium">{title}</p>
                  <p className="font-sans text-caption text-neutral-dark">{detail}</p>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>
    </main>
  );
}
