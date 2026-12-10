import { shortDate } from "../lib/format";
import type { Issue, RiskEvents } from "../lib/types";

export function RiskEventsPanel({ risk }: { risk: RiskEvents }) {
  const days = risk.daily_limit_days;
  const lines: [string, string][] = [
    [
      "Daily loss limit",
      days.length === 0
        ? "never triggered"
        : `triggered on ${days.length} day(s) (${days.slice(0, 5).map(shortDate).join(", ")}${days.length > 5 ? ", …" : ""}); ${risk.daily_limit_blocked} buy order(s) blocked`,
    ],
    ["Max open positions", `${risk.position_cap_blocked} buy order(s) blocked`],
    ["Total invested cap", `${risk.invested_cap_limited} buy order(s) resized or rejected`],
    ["Entries cancelled", `${risk.cancelled_entries} (the bar opened at or below the planned stop)`],
    ["Kill switch", risk.killed ? `ON: ${risk.kill_reason}` : "not triggered"],
  ];
  return (
    <section className="card" aria-label="Risk events">
      <h2 className="mb-3 text-xl">Risk events</h2>
      <dl className="space-y-2 text-sm">
        {lines.map(([k, v]) => (
          <div key={k} className="flex flex-col sm:flex-row sm:gap-3">
            <dt className="w-44 shrink-0 font-medium text-ink-700">{k}</dt>
            <dd className={k === "Kill switch" && risk.killed ? "font-medium text-loss" : "text-ink-700"}>{v}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function WarningsPanel({ warnings, downloaded }: { warnings: Record<string, Issue[]>; downloaded: Record<string, number> }) {
  const symbols = Object.keys(warnings);
  const total = symbols.reduce((n, s) => n + (warnings[s]?.length ?? 0), 0);
  return (
    <section className="card" aria-label="Data quality">
      <h2 className="mb-3 text-xl">Data quality</h2>
      {total === 0 ? <p className="text-sm text-ink-500">No data-quality warnings.</p> : null}
      {symbols.map((symbol) => {
        const issues = warnings[symbol] ?? [];
        if (issues.length === 0) return null;
        return (
          <div key={symbol} className="mb-3 text-sm">
            <div className="font-medium text-forest-900">{symbol} <span className="text-ink-500">({issues.length})</span></div>
            <ul className="ml-4 list-disc text-ink-700">
              {issues.slice(0, 5).map((i) => (
                <li key={`${i.date}-${i.kind}`}>{shortDate(i.date)}: {i.message}</li>
              ))}
            </ul>
            {issues.length > 5 ? <div className="ml-4 text-xs text-ink-500">and {issues.length - 5} more</div> : null}
          </div>
        );
      })}
      {Object.keys(downloaded).length > 0 ? (
        <p className="mt-2 text-xs text-ink-500">
          Downloaded: {Object.entries(downloaded).map(([s, n]) => `${s} ${n} new rows`).join(", ")}
        </p>
      ) : null}
    </section>
  );
}
