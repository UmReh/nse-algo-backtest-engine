import { money, plainNumber, shortDate, tradesToCsv } from "../lib/format";
import type { Trade } from "../lib/types";
import { Info } from "./Info";

export function downloadCsv(trades: Trade[], name: string): void {
  const url = URL.createObjectURL(new Blob([tradesToCsv(trades)], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export function TradesTable({ trades, fileName }: { trades: Trade[]; fileName: string }) {
  return (
    <section className="card" aria-label="Trades">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-xl">Trades <span className="text-sm text-ink-500">({trades.length})</span></h2>
        <button
          type="button"
          onClick={() => downloadCsv(trades, fileName)}
          className="rounded-xl border border-forest-600 px-3 py-1.5 text-sm font-medium text-forest-700 hover:bg-forest-50"
        >
          Download CSV
        </button>
      </div>
      <div className="max-h-96 overflow-auto">
        <table className="w-full text-left text-sm">
          <thead className="sticky top-0 bg-ivory-50 text-xs uppercase tracking-wide text-ink-500">
            <tr>
              {["Symbol", "Entry", "Exit", "Qty", "In", "Out", "Reason", "Bars", "Net P&L", "R"].map((h) => (
                <th key={h} className={`whitespace-nowrap px-2 py-2 font-medium ${["Qty", "In", "Out", "Bars", "Net P&L", "R"].includes(h) ? "text-right" : "text-left"}`}>
                  {h}
                  {h === "R" ? <Info term="rMultiple" anchor="card" /> : null}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {trades.map((t) => (
              <tr key={`${t.symbol}-${t.entry_date}`} className="border-t border-ivory-200">
                <td className="whitespace-nowrap px-2 py-2 font-medium text-forest-900">{t.symbol}</td>
                <td className="whitespace-nowrap px-2 py-2">{shortDate(t.entry_date)}</td>
                <td className="whitespace-nowrap px-2 py-2">{t.exit_date ? shortDate(t.exit_date) : "open"}</td>
                <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{t.quantity}</td>
                <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{plainNumber(t.entry_price)}</td>
                <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{t.exit_price === null ? "" : plainNumber(t.exit_price)}</td>
                <td className="whitespace-nowrap px-2 py-2">{t.exit_reason}</td>
                <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{t.holding_days}</td>
                {t.net_pnl === null ? (
                  <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums text-ink-500">{t.unrealised_pnl === null ? "" : `${money(t.unrealised_pnl)} unrealised`}</td>
                ) : (
                  <td className={`whitespace-nowrap px-2 py-2 text-right tabular-nums ${t.net_pnl < 0 ? "text-loss" : "text-gain"}`}>{money(t.net_pnl)}</td>
                )}
                <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{t.r_multiple === null ? "" : plainNumber(t.r_multiple)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {trades.length === 0 ? <p className="py-4 text-sm text-ink-500">No trades in this run.</p> : null}
      </div>
    </section>
  );
}
