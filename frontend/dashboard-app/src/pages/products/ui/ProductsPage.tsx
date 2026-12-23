import { ProductTable } from '@/widgets/product-table';

export function ProductsPage() {
  return (
    <main className="min-h-screen bg-neutral-light px-4 py-6 text-discord-black sm:px-6 sm:py-8 lg:px-10 lg:py-12">
      <div className="mx-auto max-w-large-desktop">
        <nav aria-label="Breadcrumb" className="mb-8 text-caption text-neutral-dark">
          <span className="font-medium text-brand-purple">Dashboard</span>
          <span className="mx-2" aria-hidden="true">
            /
          </span>
          <span>Products</span>
        </nav>

        <header className="mb-8 flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="mb-3 font-sans text-heading-ui font-semibold uppercase tracking-[0.08em] text-neutral-dark">
              Organization dashboard
            </p>
            <h1 className="font-display-nord text-heading-2-lg font-bold tracking-tight sm:text-heading-1-lg">
              Products
            </h1>
            <p className="mt-3 max-w-2xl font-sans text-body text-neutral-dark">
              Manage the products your organization offers to customers.
            </p>
          </div>
          <button
            type="button"
            className="inline-flex min-h-12 items-center justify-center rounded-standard bg-brand-purple px-6 py-3 font-body text-button font-medium text-neutral-white shadow-elevation-2 hover:bg-brand-purple-hover active:bg-brand-purple-active disabled:cursor-not-allowed disabled:opacity-50"
          >
            <span className="mr-2 text-xl leading-none" aria-hidden="true">
              +
            </span>
            Add product
          </button>
        </header>

        <ProductTable />
      </div>
    </main>
  );
}
