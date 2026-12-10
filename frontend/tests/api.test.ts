import { describe, expect, it } from "vitest";
import { ApiError, UNREACHABLE, createApi, type FetchLike } from "../src/lib/api";
import { DEFAULT_REQUEST } from "../src/lib/form";

interface Call {
  url: string;
  init?: RequestInit;
}

function fake(status: number, body: unknown, statusText = ""): { fetch: FetchLike; calls: Call[] } {
  const calls: Call[] = [];
  const fetch: FetchLike = async (url, init) => {
    calls.push({ url, init });
    const text = typeof body === "string" ? body : JSON.stringify(body);
    return new Response(text, { status, statusText });
  };
  return { fetch, calls };
}

describe("api client", () => {
  it("posts the backtest request as JSON and returns the parsed response", async () => {
    const { fetch, calls } = fake(200, { symbols: ["X.NS"], dates: 5 });
    const out = await createApi(fetch).backtest(DEFAULT_REQUEST);
    expect(out).toEqual({ symbols: ["X.NS"], dates: 5 });
    expect(calls[0]?.url).toBe("/api/backtest");
    expect(calls[0]?.init?.method).toBe("POST");
    expect(new Headers(calls[0]?.init?.headers).get("content-type")).toBe("application/json");
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual(DEFAULT_REQUEST);
  });

  it("reads the symbol list with a GET", async () => {
    const { fetch, calls } = fake(200, [{ symbol: "A.NS", rows: 3, first_date: "x", last_date: "y" }]);
    expect(await createApi(fetch).symbols()).toHaveLength(1);
    expect(calls[0]?.url).toBe("/api/symbols");
    expect(calls[0]?.init).toBeUndefined();
  });

  it("encodes the symbol in the data-quality URL", async () => {
    const { fetch, calls } = fake(200, { symbol: "^NSEI", rows: 1, errors: 0, warnings: 0, issues: [] });
    await createApi(fetch).dataQuality("^NSEI");
    expect(calls[0]?.url).toBe("/api/data-quality/%5ENSEI");
  });

  it("posts the ingest request", async () => {
    const { fetch, calls } = fake(200, { rows_added: { "A.NS": 7 } });
    const body = { symbols: ["A.NS"], start: "2024-01-01", end: "2024-02-01" };
    expect((await createApi(fetch).ingest(body)).rows_added["A.NS"]).toBe(7);
    expect(calls[0]?.url).toBe("/api/ingest");
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual(body);
  });

  it("prefixes a base URL when one is given", async () => {
    const { fetch, calls } = fake(200, []);
    await createApi(fetch, "http://127.0.0.1:8000").symbols();
    expect(calls[0]?.url).toBe("http://127.0.0.1:8000/api/symbols");
  });

  it.each([
    [400, "cash: Input should be greater than 0"],
    [404, "no stored data for NOPE.NS"],
    [502, "download failed for BAD.NS: boom"],
  ])("turns an HTTP %i into an ApiError carrying the API's own sentence", async (status, detail) => {
    const { fetch } = fake(status, { detail });
    const err = await createApi(fetch).backtest(DEFAULT_REQUEST).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(status);
    expect((err as ApiError).message).toBe(detail);
  });

  it("falls back to the status text when the error body is not JSON", async () => {
    const { fetch } = fake(500, "<html>oops</html>", "Internal Server Error");
    const err = (await createApi(fetch).symbols().catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(500);
    expect(err.message).toBe("Internal Server Error");
  });

  it("explains how to start the API when the network call itself fails", async () => {
    const down: FetchLike = async () => {
      throw new TypeError("fetch failed");
    };
    const err = (await createApi(down).symbols().catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(0);
    expect(err.message).toBe(UNREACHABLE);
    expect(err.message).toContain("uvicorn");
  });
});

describe("out-of-sample call", () => {
  const body = {
    ...DEFAULT_REQUEST, train_start: "2023-01-01", train_end: "2024-01-01", test_start: "2024-01-01",
    test_end: "2025-01-01", shorts: [5, 10], longs: [30],
  };

  it("posts the request to /api/out-of-sample and returns the parsed response", async () => {
    const { fetch, calls } = fake(200, { best: { short: 5, long: 30 }, warnings: [] });
    const out = await createApi(fetch).outOfSample(body);
    expect(out.best).toEqual({ short: 5, long: 30 });
    expect(calls[0]?.url).toBe("/api/out-of-sample");
    expect(calls[0]?.init?.method).toBe("POST");
    expect(JSON.parse(String(calls[0]?.init?.body))).toEqual(body);
  });

  it("surfaces the API's sentence when the windows overlap", async () => {
    const detail = "the test period must start on or after the end of the training period (no overlap)";
    const { fetch } = fake(400, { detail });
    const err = (await createApi(fetch).outOfSample(body).catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(400);
    expect(err.message).toBe(detail);
  });
});

describe("deployment settings", () => {
  it("asks the API what this deployment is, with a relative URL (works behind the dev proxy and on Vercel)", async () => {
    const reply = { demo: true, symbols: ["A.NS"], first_date: "2023-01-02", last_date: "2024-12-31" };
    const { fetch, calls } = fake(200, reply);
    expect(await createApi(fetch).config()).toEqual(reply);
    expect(calls[0]?.url).toBe("/api/config");
  });

  it("never builds an absolute URL unless it is told to: every path starts with /api", async () => {
    const { fetch, calls } = fake(200, {});
    const api = createApi(fetch);
    await Promise.all([api.symbols(), api.config(), api.backtest(DEFAULT_REQUEST), api.dataQuality("A.NS")]);
    expect(calls.map((c) => c.url).every((u) => u.startsWith("/api/"))).toBe(true);
  });

  it("shows the server's 403 and 429 messages as they are", async () => {
    const forbidden = fake(403, { detail: "disabled in the public demo" });
    await expect(createApi(forbidden.fetch).ingest({ symbols: ["A.NS"], start: "2024-01-01", end: "2024-02-01" })).rejects.toThrow("disabled in the public demo");
    const limited = fake(429, { detail: "The demo allows 20 runs of this kind per minute per visitor." });
    await expect(createApi(limited.fetch).backtest(DEFAULT_REQUEST)).rejects.toThrow("20 runs");
  });
});
