import { Api, ApiError } from "./api";
import type { Store } from "./store";
import type { ChatMessage } from "./types";

function newMessageId(win: Window): string {
  const bytes = new Uint8Array(12);
  win.crypto.getRandomValues(bytes);
  return "c" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** The conversation protocol: the visitor token, history, and idempotent sends. */
export class Chat {
  private token: string | null;

  constructor(
    private readonly api: Api,
    private readonly store: Store,
    private readonly win: Window,
  ) {
    this.token = store.get("token");
  }

  private async ensureToken(): Promise<string> {
    if (this.token === null) {
      this.token = await this.api.createVisitor();
      this.store.set("token", this.token);
    }
    return this.token;
  }

  /** Runs ``call`` with the visitor token; a rejected token is replaced once. */
  private async withToken<T>(call: (token: string) => Promise<T>): Promise<T> {
    try {
      return await call(await this.ensureToken());
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 401) throw error;
      this.token = null;
      this.store.remove("token");
      return call(await this.ensureToken());
    }
  }

  history(): Promise<ChatMessage[]> {
    return this.withToken((token) => this.api.history(token));
  }

  /** Sends one message. The reply, or ``null`` when the server gave none. */
  send(text: string, page: { url: string; title: string }): Promise<ChatMessage | null> {
    const id = newMessageId(this.win);
    return this.withToken(async (token) => {
      try {
        return await this.api.send(token, text, id, page);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          // The same message is still being answered: its reply will be in the history.
          const messages = await this.api.history(token);
          return [...messages].reverse().find((m) => m.role === "bot") ?? null;
        }
        throw error;
      }
    });
  }
}
