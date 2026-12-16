import type { ChatMessage, PublicConfig } from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly retryAfter?: number,
  ) {
    super(`${status} ${code}`);
  }
}

type Fetch = typeof fetch;

/** The only network code of the script: it talks to its own API and nothing else. */
export class Api {
  constructor(
    private readonly base: string,
    private readonly key: string,
    private readonly fetchFn: Fetch,
  ) {}

  private async request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (init.body) headers["Content-Type"] = "application/json";
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await this.fetchFn(this.base + path, {
      ...init,
      headers,
      credentials: "omit",
      mode: "cors",
      referrerPolicy: "no-referrer",
    });
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      /* an empty or non-JSON body */
    }
    if (!response.ok) {
      const code = (payload as { error?: { code?: string } } | null)?.error?.code ?? "error";
      const retry = Number(response.headers.get("Retry-After"));
      throw new ApiError(response.status, code, Number.isFinite(retry) && retry > 0 ? retry : undefined);
    }
    return payload as T;
  }

  config(): Promise<PublicConfig> {
    return this.request(`/config?key=${encodeURIComponent(this.key)}`);
  }

  async createVisitor(): Promise<string> {
    const body = await this.request<{ token: string }>("/visitors", {
      method: "POST",
      body: JSON.stringify({ key: this.key }),
    });
    return body.token;
  }

  async history(token: string): Promise<ChatMessage[]> {
    const body = await this.request<{ messages: ChatMessage[] }>(
      `/messages?key=${encodeURIComponent(this.key)}`,
      {},
      token,
    );
    return body.messages;
  }

  async send(
    token: string,
    text: string,
    clientMessageId: string,
    page: { url: string; title: string },
  ): Promise<ChatMessage | null> {
    const body = await this.request<{ message: ChatMessage | null }>(
      "/messages",
      {
        method: "POST",
        body: JSON.stringify({ key: this.key, text, client_message_id: clientMessageId, page }),
      },
      token,
    );
    return body.message;
  }
}
