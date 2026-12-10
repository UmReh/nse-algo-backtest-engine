import { money, percent, signedPercent } from "../lib/format";
import { Info } from "./Info";
import type { SymbolRow } from "../lib/types";

export function PerSymbolTable({ rows }: { rows: SymbolRow[] }) {
  return (
    <section className="card" aria-label="Per symbol">
      <h2 className="mb-3 text-xl">Per symbol</h2>
      <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-ink-500">
          <tr>
            {["Symbol", "Trades", "Win rate", "Net P&L", "Exposure", "Stop exits", "Buy and hold", "Open"].map((h) => (
              <th key={h} className={`whitespace-nowrap px-2 py-2 font-medium ${h === "Symbol" || h === "Open" ? "text-left" : "text-right"}`}>
                {h}
                {h === "Exposure" ? <Info term="exposure" anchor="card" /> : null}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.symbol} className="border-t border-ivory-200">
              <td className="whitespace-nowrap px-2 py-2 font-medium text-forest-900">{r.symbol}</td>
              <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{r.trades}</td>
              <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{percent(r.win_rate, 0)}</td>
              <td className={`whitespace-nowrap px-2 py-2 text-right tabular-nums ${r.net_pnl < 0 ? "text-loss" : "text-gain"}`}>{money(r.net_pnl)}</td>
              <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{percent(r.exposure, 0)}</td>
              <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{r.stop_exits}</td>
              <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{signedPercent(r.buy_and_hold)}</td>
              <td className="whitespace-nowrap px-2 py-2 text-ink-500">
                {r.open_shares > 0 ? `${r.open_shares} sh, ${money(r.unrealised_pnl)}` : "none"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </section>
  );
}
