// The ONE API client of the panel. Every call to the backend goes through here.
// `createApi` takes the fetch function and a base URL so tests can run it without a network.

import type {
  AppConfig,
  BacktestRequest,
  BacktestResponse,
  DataQuality,
  IngestRequest,
  IngestResponse,
  OutOfSampleRequest,
  OutOfSampleResponse,
  SymbolInfo,
} from "./types";

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

/** An error the user can read: `message` is the API's own sentence (or a plain explanation). */
export class ApiError extends Error {
  readonly status: number; // HTTP status; 0 means the API could not be reached at all
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export const UNREACHABLE =
  "Cannot reach the API. Start it with: python -m uvicorn api.main:app (see the README).";

async function readError(res: Response): Promise<string> {
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const detail = (body as { detail: unknown }).detail;
      if (typeof detail === "string" && detail.length > 0) return detail;
    }
  } catch {
    // the body was not JSON: fall through to the status text
  }
  return res.statusText || `The API answered HTTP ${res.status}`;
}

export function createApi(fetchImpl: FetchLike = (i, o) => fetch(i, o), baseUrl = "") {
  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    let res: Response;
    try {
      res = await fetchImpl(`${baseUrl}${path}`, init);
    } catch {
      throw new ApiError(0, UNREACHABLE);
    }
    if (!res.ok) throw new ApiError(res.status, await readError(res));
    return (await res.json()) as T;
  }

  const post = (body: unknown): RequestInit => ({
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });

  return {
    config: () => request<AppConfig>("/api/config"),
    symbols: () => request<SymbolInfo[]>("/api/symbols"),
    dataQuality: (symbol: string) =>
      request<DataQuality>(`/api/data-quality/${encodeURIComponent(symbol)}`),
    backtest: (req: BacktestRequest) => request<BacktestResponse>("/api/backtest", post(req)),
    outOfSample: (req: OutOfSampleRequest) =>
      request<OutOfSampleResponse>("/api/out-of-sample", post(req)),
    ingest: (req: IngestRequest) => request<IngestResponse>("/api/ingest", post(req)),
  };
}

export type Api = ReturnType<typeof createApi>;
