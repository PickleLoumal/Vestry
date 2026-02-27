import fs from "node:fs";
import createClient from "openapi-fetch";

import type { CliConfig } from "../config";
import type { paths } from "./schema";

export interface RequestOptions {
  query?: Record<string, unknown>;
  path?: Record<string, string | number>;
  body?: unknown;
}

export class ApiClientError extends Error {
  status: number;
  payload: unknown;

  constructor(status: number, message: string, payload?: unknown) {
    super(message);
    this.status = status;
    this.payload = payload;
    this.name = "ApiClientError";
  }
}

export class ApiClient {
  private readonly config: CliConfig;
  private readonly client: ReturnType<typeof createClient<paths>>;

  constructor(config: CliConfig) {
    this.config = config;
    this.client = createClient<paths>({
      baseUrl: config.apiUrl,
      headers: this.buildHeaders()
    });
  }

  getConfig(): CliConfig {
    return this.config;
  }

  private buildHeaders(extra?: HeadersInit): HeadersInit {
    const headers: HeadersInit = {
      "Content-Type": "application/json"
    };
    if (this.config.token) {
      headers.Authorization = `Bearer ${this.config.token}`;
    }
    return { ...headers, ...(extra || {}) };
  }

  private toErrorMessage(status: number, payload: unknown): string {
    if (typeof payload === "object" && payload !== null && "detail" in payload) {
      return String((payload as { detail: unknown }).detail);
    }
    return `API Error ${status}`;
  }

  private toNetworkError(error: unknown): ApiClientError {
    const detail = error instanceof Error ? error.message : String(error);
    return new ApiClientError(0, "Network request failed. Verify API URL and server availability.", {
      detail
    });
  }

  private async execute<T>(fn: () => Promise<T>): Promise<T> {
    try {
      return await fn();
    } catch (error) {
      if (error instanceof ApiClientError) {
        throw error;
      }
      throw this.toNetworkError(error);
    }
  }

  private ensureAuth(): void {
    if (!this.config.token) {
      throw new ApiClientError(
        401,
        "Missing API token. Set VESTRY_API_TOKEN or run `vestry auth set --token <token>`.",
      );
    }
  }

  async get(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.GET(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        }
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async post(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.POST(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async put(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PUT(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async patch(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PATCH(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        },
        body: options?.body as never
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async delete(path: string, options?: RequestOptions): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.DELETE(path as never, {
        params: {
          query: (options?.query ?? {}) as never,
          path: (options?.path ?? {}) as never
        }
      } as never);
      if (error || !response.ok) {
        const payload = error ?? (await response.json().catch(() => undefined));
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }

  async postMultipart(
    path: string,
    fileField: string,
    filePath: string,
    fields?: Record<string, string>,
    extraHeaders?: Record<string, string>,
  ): Promise<unknown> {
    this.ensureAuth();
    return this.execute(async () => {
      const form = new FormData();
      const blob = new Blob([fs.readFileSync(filePath)]);
      form.append(fileField, blob, filePath.split("/").pop() ?? "upload.csv");
      for (const [key, value] of Object.entries(fields ?? {})) {
        form.append(key, value);
      }

      const headers: HeadersInit = {};
      if (this.config.token) {
        headers.Authorization = `Bearer ${this.config.token}`;
      }
      if (extraHeaders) {
        for (const [key, value] of Object.entries(extraHeaders)) {
          headers[key] = value;
        }
      }

      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: "POST",
        headers,
        body: form
      });

      const payload = await response.json().catch(async () => ({ detail: await response.text() }));
      if (!response.ok) {
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return payload;
    });
  }

  async streamNdjson(
    path: string,
    body: unknown,
    onChunk: (chunk: unknown) => void,
  ): Promise<void> {
    this.ensureAuth();
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path}`, {
        method: "POST",
        headers: this.buildHeaders(),
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        const payload = await response.text().catch(() => "");
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`);
      }

      if (!response.body) {
        throw new ApiClientError(500, "Streaming response had no body");
      }

      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          try {
            onChunk(JSON.parse(trimmed));
          } catch {
            onChunk({ type: "raw", data: trimmed });
          }
        }
      }

      const tail = buffer.trim();
      if (tail) {
        try {
          onChunk(JSON.parse(tail));
        } catch {
          onChunk({ type: "raw", data: tail });
        }
      }
    });
  }
}
