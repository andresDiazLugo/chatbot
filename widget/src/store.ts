/** localStorage, namespaced by the public key. Storage can be blocked: every call is safe. */
export class Store {
  constructor(
    private readonly storage: () => Storage,
    private readonly key: string,
  ) {}

  private name(field: string): string {
    return `microhub:${this.key}:${field}`;
  }

  get(field: string): string | null {
    try {
      return this.storage().getItem(this.name(field));
    } catch {
      return null;
    }
  }

  set(field: string, value: string): void {
    try {
      this.storage().setItem(this.name(field), value);
    } catch {
      /* private mode or blocked storage: the chat still works for this page */
    }
  }

  remove(field: string): void {
    try {
      this.storage().removeItem(this.name(field));
    } catch {
      /* ignore */
    }
  }
}
