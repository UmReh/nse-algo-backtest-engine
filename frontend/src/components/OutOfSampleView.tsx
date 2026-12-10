import { money, percent, plainNumber, shortDate, signedPercent } from "../lib/format";
import type { GlossaryKey } from "../lib/glossary";
import type { Metrics, OutOfSampleResponse, Period } from "../lib/types";
import { Info } from "./Info";

const pct = (x: number | null, digits = 0) => (x === null ? "n/a" : percent(x, digits));

function PeriodCard({ title, period, tone }: { title: string; period: Period; tone: "in" | "out" }) {
  const m: Metrics = period.metrics;
  const terms: Record<string, GlossaryKey> = { Sharpe: "sharpe", "Max drawdown": "maxDrawdown", Exposure: "exposure" };
  const rows: [string, string][] = [
    ["Final equity", money(m.final_equity)],
    ["Total return", signedPercent(m.total_return)],
    ["Max drawdown", percent(m.max_drawdown)],
    ["Sharpe", plainNumber(m.sharpe)],
    ["Closed trades", String(m.num_trades)],
    ["Win rate", percent(m.win_rate, 0)],
    ["Exposure", pct(m.pct_bars_invested)],
    ["Buy and hold", signedPercent(period.buy_and_hold)],
  ];
  return (
    <div className={`card ${tone === "out" ? "ring-2 ring-forest-300" : ""}`} aria-label={title}>
      <h3 className="text-lg">{title}</h3>
      <p className="mb-3 text-xs text-ink-500">
        {shortDate(period.start)} to {shortDate(period.end)} · pair {period.short}/{period.long}
      </p>
      <dl className="space-y-1.5 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4">
            <dt className="text-ink-500">
              {k}
              {terms[k] ? <Info term={terms[k]} /> : null}
            </dt>
            <dd className="font-medium text-ink-900">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function OutOfSampleView({ data }: { data: OutOfSampleResponse }) {
  const c = data.config;
  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-500">
        {c.symbols.join(", ")} · chosen on {shortDate(c.train_start)} to {shortDate(c.train_end)}, tested untouched on{" "}
        {shortDate(c.test_start)} to {shortDate(c.test_end)}
      </p>

      {data.overfit_warning ? (
        <div role="alert" aria-label="Overfitting warning" className="rounded-xl border border-loss/40 bg-loss/10 px-4 py-3 text-sm text-loss">
          <div className="font-semibold">Possible overfitting</div>
          <ul className="ml-5 list-disc">
            {data.warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        </div>
      ) : (
        <div aria-label="No overfitting warning" className="rounded-xl bg-forest-50 px-4 py-3 text-sm text-forest-800">
          No overfitting warning: the Sharpe drop is within the limit and the result did not flip from profit to loss.
        </div>
      )}

      <section className="grid gap-4 md:grid-cols-2" aria-label="In-sample against out-of-sample">
        <PeriodCard title="In-sample" period={data.in_sample} tone="in" />
        <PeriodCard title="Out-of-sample" period={data.out_of_sample} tone="out" />
      </section>
      <p className="text-sm text-ink-700">
        Sharpe {plainNumber(data.in_sample.metrics.sharpe)} in-sample, {plainNumber(data.out_of_sample.metrics.sharpe)} out-of-sample
        (drop {plainNumber(data.sharpe_drop)}).
      </p>

      <section className="card overflow-x-auto" aria-label="Window grid">
        <h2 className="mb-1 text-xl">Grid on the training period</h2>
        <p className="mb-3 text-xs text-ink-500">
          Ranked by Sharpe (ties: higher return, then smaller windows). Median Sharpe of the {data.grid.length} pairs:{" "}
          {plainNumber(data.grid_median_sharpe)}; the chosen pair is the best of them, which flatters it.
        </p>
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-ink-500">
            <tr>
              {["Rank", "Short / long", "Closed trades", "Return", "Sharpe", "Max drawdown", "Buy and hold"].map((h) => (
                <th key={h} className={`whitespace-nowrap px-2 py-2 font-medium ${h === "Short / long" ? "text-left" : "text-right"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.grid.map((g, i) => {
              const chosen = g.short === data.best.short && g.long === data.best.long;
              return (
                <tr key={`${g.short}-${g.long}`} className={`border-t border-ivory-200 ${chosen ? "bg-forest-50 font-medium" : ""}`}>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{i + 1}</td>
                  <td className="whitespace-nowrap px-2 py-2">
                    {g.short} / {g.long}
                    {chosen ? <span className="ml-2 rounded-full bg-forest-700 px-2 py-0.5 text-xs text-ivory-50">chosen</span> : null}
                  </td>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{g.metrics.num_trades}</td>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{signedPercent(g.metrics.total_return)}</td>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{plainNumber(g.metrics.sharpe)}</td>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{percent(g.metrics.max_drawdown)}</td>
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{signedPercent(g.buy_and_hold)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>

      <p className="text-xs text-ink-500">
        Every run starts cold, so long windows spend their first bars warming up. One test period is one sample: even a pass is weak evidence.
      </p>
    </div>
  );
}
