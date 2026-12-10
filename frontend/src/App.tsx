import { useEffect, useState } from "react";
import { ApiError, createApi, type Api } from "./lib/api";
import { DEFAULT_REQUEST, joinSymbols, parseSymbols } from "./lib/form";
import type { BacktestRequest, BacktestResponse, SymbolInfo } from "./lib/types";
import { Results } from "./components/Results";
import { Sidebar } from "./components/Sidebar";

const defaultApi = createApi();
const messageOf = (e: unknown): string => (e instanceof ApiError ? e.message : "Something unexpected went wrong.");

export function App({ api = defaultApi }: { api?: Api }) {
  const [form, setForm] = useState<BacktestRequest>(DEFAULT_REQUEST);
  const [symbolText, setSymbolText] = useState(joinSymbols(DEFAULT_REQUEST.symbols));
  const [stored, setStored] = useState<SymbolInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");

  const refreshStored = () => api.symbols().then(setStored).catch((e: unknown) => setNote(messageOf(e)));
  useEffect(() => {
    void refreshStored();
  }, [api]);

  const run = async () => {
    const symbols = parseSymbols(symbolText);
    if (symbols.length === 0) {
      setError("Enter at least one symbol.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setResult(await api.backtest({ ...form, symbols }));
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setLoading(false);
    }
  };

  const download = async () => {
    const symbols = parseSymbols(symbolText);
    if (symbols.length === 0) {
      setError("Enter at least one symbol.");
      return;
    }
    setDownloading(true);
    setError("");
    try {
      const out = await api.ingest({ symbols, start: form.start, end: form.end });
      setNote(`Stored: ${Object.entries(out.rows_added).map(([s, n]) => `${s} ${n} new rows`).join(", ")}.`);
      await refreshStored();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="min-h-screen lg:flex">
      <Sidebar
        form={form}
        symbolText={symbolText}
        stored={stored}
        loading={loading}
        downloading={downloading}
        onForm={(patch) => setForm((f) => ({ ...f, ...patch }))}
        onSymbolText={setSymbolText}
        onRun={() => void run()}
        onDownload={() => void download()}
      />
      <main className="flex-1 space-y-6 p-6 lg:p-10">
        {error ? (
          <div role="alert" className="rounded-xl border border-loss/40 bg-loss/10 px-4 py-3 text-sm text-loss">
            {error}
          </div>
        ) : null}
        {note ? <div className="rounded-xl bg-forest-50 px-4 py-3 text-sm text-forest-800">{note}</div> : null}
        {loading ? (
          <div className="card text-sm text-ink-500" role="status">Running the backtest…</div>
        ) : result ? (
          <Results data={result} />
        ) : (
          <div className="card">
            <h2 className="mb-1 text-2xl">Ready when you are</h2>
            <p className="text-sm text-ink-500">
              Choose symbols and settings on the left, then press Run backtest. The panel only displays what the engine returns.
            </p>
          </div>
        )}
      </main>
    </div>
  );
}
