import { shortDate } from "../lib/format";
import { joinSymbols, parseSymbols } from "../lib/form";
import type { BacktestRequest, SymbolInfo } from "../lib/types";
import { Field, Group, NumberField, Toggle } from "./Fields";

export interface SidebarProps {
  form: BacktestRequest;
  symbolText: string;
  stored: SymbolInfo[];
  loading: boolean;
  downloading: boolean;
  onForm: (patch: Partial<BacktestRequest>) => void;
  onSymbolText: (text: string) => void;
  onRun: () => void;
  onDownload: () => void;
  demoNote?: string; // set in the public demo: data is read-only, so downloads are hidden
  lastRun?: string; // "Last run: 14:05 · 1.2 s", empty before the first run
}

export function Sidebar(p: SidebarProps) {
  const chosen = new Set(parseSymbols(p.symbolText));
  const toggleSymbol = (symbol: string) => {
    const next = chosen.has(symbol)
      ? parseSymbols(p.symbolText).filter((s) => s !== symbol)
      : [...parseSymbols(p.symbolText), symbol];
    p.onSymbolText(joinSymbols(next));
  };
  return (
    <aside className="flex flex-col border-ivory-300 bg-ivory-50 px-6 pt-6 lg:sticky lg:top-0 lg:h-screen lg:w-[22rem] lg:shrink-0 lg:overflow-y-auto lg:border-r">
      <h1 className="text-3xl font-medium">Umer's Algo Engine</h1>
      <p className="mb-5 text-sm text-ink-500">Backtest a moving-average strategy on stored NSE data.</p>
      {p.demoNote ? (
        <p role="note" className="-mt-2 mb-5 rounded-xl bg-forest-50 px-3 py-2 text-xs font-medium text-forest-800 ring-1 ring-forest-200">
          {p.demoNote}
        </p>
      ) : null}
      <form
        className="flex flex-1 flex-col"
        onSubmit={(e) => {
          e.preventDefault();
          p.onRun();
        }}
      >
        {/* pb-28 = the footer's height (h-24, 6rem) + 1rem, so the last field ends clear of it */}
        <div className="flex flex-1 flex-col gap-4 pb-28">
        <Group title="Data" defaultOpen>
          <Field label="Symbols" hint="Separate with commas or spaces.">
            <textarea
              className="field-input"
              rows={2}
              value={p.symbolText}
              onChange={(e) => p.onSymbolText(e.target.value)}
            />
          </Field>
          {p.stored.length > 0 ? (
            <div className="flex flex-wrap gap-2" aria-label="Stored symbols">
              {p.stored.map((s) => (
                <button
                  type="button"
                  key={s.symbol}
                  onClick={() => toggleSymbol(s.symbol)}
                  title={`${s.rows} bars, ${shortDate(s.first_date)} to ${shortDate(s.last_date)}`}
                  className={`rounded-full px-3 py-1 text-xs ring-1 ${
                    chosen.has(s.symbol)
                      ? "bg-forest-700 text-ivory-50 ring-forest-700"
                      : "bg-white text-ink-700 ring-ivory-300 hover:bg-ivory-100"
                  }`}
                >
                  {s.symbol}
                </button>
              ))}
            </div>
          ) : null}
          <div className="grid grid-cols-2 gap-3">
            <Field label="Start">
              <input className="field-input" type="date" value={p.form.start} onChange={(e) => p.onForm({ start: e.target.value })} />
            </Field>
            <Field label="End (exclusive)">
              <input className="field-input" type="date" value={p.form.end} onChange={(e) => p.onForm({ end: e.target.value })} />
            </Field>
          </div>
          {p.demoNote ? null : (
            <>
              <Toggle
                label="Use stored data only"
                hint="Untick to download missing data before the run."
                checked={p.form.offline}
                onChange={(offline) => p.onForm({ offline })}
              />
              <button
                type="button"
                onClick={p.onDownload}
                disabled={p.downloading}
                className="w-full rounded-xl border border-forest-600 px-3 py-2 text-sm font-medium text-forest-700 hover:bg-forest-50 disabled:opacity-60"
              >
                {p.downloading ? "Downloading…" : "Download data for these symbols"}
              </button>
            </>
          )}
        </Group>

        <Group title="Strategy" defaultOpen>
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Short window" value={p.form.short} min={1} step={1} onChange={(short) => p.onForm({ short })} />
            <NumberField label="Long window" value={p.form.long} min={2} step={1} onChange={(long) => p.onForm({ long })} />
          </div>
        </Group>

        <Group title="Sizing and risk">
          <Field label="Sizing">
            <select className="field-input" value={p.form.sizing} onChange={(e) => p.onForm({ sizing: e.target.value as BacktestRequest["sizing"] })}>
              <option value="risk">Risk-based (stop = 2 × ATR)</option>
              <option value="fixed">Fixed 10% of equity</option>
            </select>
          </Field>
          <NumberField label="Risk per trade (%)" value={p.form.risk_per_trade_pct} onChange={(risk_per_trade_pct) => p.onForm({ risk_per_trade_pct })} hint="Risk-based sizing only." />
          <Toggle label="Stop-loss exits" hint="Risk-based sizing only." checked={p.form.stops} onChange={(stops) => p.onForm({ stops })} />
          <NumberField label="Max position per symbol (%)" value={p.form.max_position_pct} onChange={(max_position_pct) => p.onForm({ max_position_pct })} />
          <NumberField label="Starting cash (₹)" value={p.form.cash} onChange={(cash) => p.onForm({ cash })} />
        </Group>

        <Group title="Portfolio limits">
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Max open positions" value={p.form.max_positions} step={1} min={0} onChange={(max_positions) => p.onForm({ max_positions })} hint="0 = off" />
            <NumberField label="Max invested (%)" value={p.form.max_invested_pct} onChange={(max_invested_pct) => p.onForm({ max_invested_pct })} hint="0 = off" />
            <NumberField label="Daily loss limit (%)" value={p.form.daily_loss_limit_pct} onChange={(daily_loss_limit_pct) => p.onForm({ daily_loss_limit_pct })} hint="0 = off" />
            <NumberField label="Kill switch (%)" value={p.form.kill_switch_pct} onChange={(kill_switch_pct) => p.onForm({ kill_switch_pct })} hint="Drawdown from peak" />
          </div>
        </Group>

        <Group title="Costs">
          <Field label="Slippage" hint={p.form.slippage === "flat" ? "0.05% of the price on every fill." : "max(0.05%, k × ATR/close): grows when the stock is volatile."}>
            <select className="field-input" value={p.form.slippage} onChange={(e) => p.onForm({ slippage: e.target.value as BacktestRequest["slippage"] })}>
              <option value="flat">Flat 0.05%</option>
              <option value="vol">Volatility-based</option>
            </select>
          </Field>
          {p.form.slippage === "vol" ? (
            <NumberField label="k (× ATR/close)" value={p.form.slippage_k} step={0.01} min={0} onChange={(slippage_k) => p.onForm({ slippage_k })} hint="0.05 = 5% of a day's typical move." />
          ) : null}
        </Group>

        </div>

        {/* The footer overlays the padding above (-mt-24 = its own height), so it sticks to the bottom edge while the sections scroll under it. */}
        <div className="sticky bottom-0 z-10 -mx-6 -mt-24 h-24 border-t border-[#E4DCCB] bg-ivory-50 px-6 pt-3 shadow-[0_-8px_14px_-8px_rgba(11,40,27,0.14)] before:pointer-events-none before:absolute before:inset-x-0 before:-top-7 before:h-6 before:bg-gradient-to-t before:from-ivory-50 before:to-transparent">
          <button
            type="submit"
            disabled={p.loading}
            aria-busy={p.loading}
            className="w-full rounded-xl bg-forest-800 px-4 py-3 text-sm font-semibold text-ivory-50 shadow-card hover:bg-forest-700 disabled:cursor-wait disabled:opacity-70"
          >
            {p.loading ? "Running…" : "Run backtest"}
          </button>
          <p className="mt-2 text-center text-xs text-ink-500" aria-live="polite">
            {p.lastRun || "Not run yet"}
          </p>
        </div>
      </form>
    </aside>
  );
}
