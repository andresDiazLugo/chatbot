export function ProductTable() {
  return (
    <section className="overflow-hidden rounded-very border border-neutral-border bg-neutral-white shadow-elevation-1">
      <div className="flex flex-col gap-4 border-b border-neutral-border p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6">
        <div>
          <h2 className="font-body text-heading-2-md font-bold text-discord-black">All products</h2>
          <p className="mt-1 font-sans text-caption text-neutral-dark">
            0 products in this organization
          </p>
        </div>
        <label className="sr-only" htmlFor="product-search">
          Search products
        </label>
        <input
          id="product-search"
          type="search"
          placeholder="Search products"
          className="min-h-11 w-full rounded-standard border border-neutral-border bg-neutral-white px-4 font-sans text-input text-neutral-charcoal placeholder:text-neutral-medium focus:border-brand-purple focus:outline-none focus:ring-4 focus:ring-brand-purple/10 sm:max-w-xs"
        />
      </div>

      <div className="flex min-h-64 flex-col items-center justify-center px-6 py-12 text-center">
        <div
          className="mb-5 flex h-16 w-16 items-center justify-center rounded-very bg-brand-purple/10 text-3xl text-brand-purple"
          aria-hidden="true"
        >
          ✦
        </div>
        <h3 className="font-display text-heading-2-sm font-semibold text-discord-black">
          No products yet
        </h3>
        <p className="mt-2 max-w-md font-sans text-body text-neutral-dark">
          Add your first product to start building your organization catalog.
        </p>
        <button
          type="button"
          className="mt-6 min-h-12 rounded-standard border border-brand-purple px-6 py-3 font-body text-button font-medium text-brand-purple hover:bg-brand-purple/10"
        >
          Create your first product
        </button>
      </div>
    </section>
  );
}
