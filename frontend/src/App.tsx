import { useEffect, useRef, useState } from "react";
import { ApiError, createApi, type Api } from "./lib/api";
import { demoNote, lastRunText } from "./lib/format";
import { DEFAULT_OOS, DEFAULT_REQUEST, joinSymbols, parseIntList, parseSymbols, settingsOf } from "./lib/form";
import type { AppConfig, BacktestRequest, BacktestResponse, OutOfSampleResponse, SymbolInfo } from "./lib/types";
import { OutOfSamplePanel, oosGridText, type OosForm } from "./components/OutOfSamplePanel";
import { OutOfSampleView } from "./components/OutOfSampleView";
import { EmptyState } from "./components/EmptyState";
import { Results } from "./components/Results";
import { Sidebar } from "./components/Sidebar";

const defaultApi = createApi();
type Tab = "backtest" | "oos";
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
  const [tab, setTab] = useState<Tab>("backtest");
  const [oosForm, setOosForm] = useState<OosForm>({
    ...DEFAULT_OOS,
    shorts: oosGridText(DEFAULT_OOS.shorts),
    longs: oosGridText(DEFAULT_OOS.longs),
  });
  const [oosResult, setOosResult] = useState<OutOfSampleResponse | null>(null);
  const [oosLoading, setOosLoading] = useState(false);
  const [lastRun, setLastRun] = useState("");
  const [config, setConfig] = useState<AppConfig | null>(null);
  const demo = config?.demo === true;

  const main = useRef<HTMLElement>(null);
  const showResults = () => {
    // below 1024px the form sits above the results: bring them into view
    if (window.matchMedia("(max-width: 1023px)").matches) main.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const refreshStored = () => api.symbols().then(setStored).catch((e: unknown) => setNote(messageOf(e)));
  useEffect(() => {
    void refreshStored();
    // an API without /api/config (an older backend) simply means "not a demo"
    api.config().then(setConfig).catch(() => setConfig(null));
  }, [api]);

  // time one run for the "Last run" line under the Run button
  const timed = async <T,>(work: () => Promise<T>): Promise<T> => {
    const t0 = performance.now();
    const out = await work();
    setLastRun(lastRunText(new Date(), performance.now() - t0));
    return out;
  };

  const run = async () => {
    const symbols = parseSymbols(symbolText);
    if (symbols.length === 0) {
      setError("Enter at least one symbol.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setResult(await timed(() => api.backtest({ ...form, symbols, offline: demo || form.offline })));
      showResults();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setLoading(false);
    }
  };

  const runOos = async () => {
    const symbols = parseSymbols(symbolText);
    if (symbols.length === 0) {
      setError("Enter at least one symbol.");
      return;
    }
    setOosLoading(true);
    setError("");
    try {
      setOosResult(
        await timed(() =>
          api.outOfSample({
            ...settingsOf(form),
            offline: demo || form.offline,
            symbols,
            train_start: oosForm.train_start,
            train_end: oosForm.train_end,
            test_start: oosForm.test_start,
            test_end: oosForm.test_end,
            shorts: parseIntList(oosForm.shorts),
            longs: parseIntList(oosForm.longs),
          }),
        ),
      );
      showResults();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setOosLoading(false);
    }
  };

  const download = async (start = form.start, end = form.end) => {
    const symbols = parseSymbols(symbolText);
    if (symbols.length === 0) {
      setError("Enter at least one symbol.");
      return;
    }
    setDownloading(true);
    setError("");
    try {
      const out = await api.ingest({ symbols, start, end });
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
        lastRun={lastRun}
        demoNote={demo && config ? demoNote(config) : undefined}
      />
      <main ref={main} className="flex-1 space-y-6 p-6 lg:p-10">
        <nav className="flex gap-2" role="tablist" aria-label="Views">
          {(
            [
              ["backtest", "Backtest"],
              ["oos", "Out-of-sample"],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={`rounded-full px-4 py-1.5 text-sm font-medium ring-1 ${
                tab === id ? "bg-forest-800 text-ivory-50 ring-forest-800" : "bg-white text-ink-700 ring-ivory-300 hover:bg-ivory-100"
              }`}
            >
              {label}
            </button>
          ))}
        </nav>
        {error ? (
          <div role="alert" className="rounded-xl border border-loss/40 bg-loss/10 px-4 py-3 text-sm text-loss">
            {error}
          </div>
        ) : null}
        {note ? <div className="rounded-xl bg-forest-50 px-4 py-3 text-sm text-forest-800">{note}</div> : null}
        {tab === "backtest" ? (
          loading ? (
            <div className="card text-sm text-ink-500" role="status">Running the backtest…</div>
          ) : result ? (
            <Results data={result} />
          ) : (
            <EmptyState />
          )
        ) : (
          <>
            <OutOfSamplePanel
              form={oosForm}
              symbols={parseSymbols(symbolText)}
              loading={oosLoading}
              downloading={downloading}
              onForm={(patch) => setOosForm((f) => ({ ...f, ...patch }))}
              onRun={() => void runOos()}
              onDownload={() => void download(oosForm.train_start, oosForm.test_end)}
              demo={demo}
            />
            {oosLoading ? (
              <div className="card text-sm text-ink-500" role="status">Running the grid on the training period, then the test…</div>
            ) : oosResult ? (
              <OutOfSampleView data={oosResult} />
            ) : null}
          </>
        )}
      </main>
    </div>
  );
}
