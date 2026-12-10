import { shortDate } from "../lib/format";
import type { Issue, RiskEvents } from "../lib/types";
import { Pill } from "./Pill";

type Row = { label: string; tone: "ok" | "warn" | "bad"; pill: string; detail?: string };

export function RiskEventsPanel({ risk }: { risk: RiskEvents }) {
  const days = risk.daily_limit_days;
  const rows: Row[] = [
    days.length === 0
      ? { label: "Daily loss limit", tone: "ok", pill: "Not triggered" }
      : {
          label: "Daily loss limit",
          tone: "warn",
          pill: `Triggered on ${days.length} day(s)`,
          detail: `${days.slice(0, 5).map(shortDate).join(", ")}${days.length > 5 ? ", …" : ""}; ${risk.daily_limit_blocked} buy order(s) blocked`,
        },
    risk.position_cap_blocked === 0
      ? { label: "Max open positions", tone: "ok", pill: "Not triggered" }
      : { label: "Max open positions", tone: "warn", pill: `${risk.position_cap_blocked} buy order(s) blocked` },
    risk.invested_cap_limited === 0
      ? { label: "Total invested cap", tone: "ok", pill: "Not triggered" }
      : { label: "Total invested cap", tone: "warn", pill: `${risk.invested_cap_limited} buy order(s) resized or rejected` },
    risk.cancelled_entries === 0
      ? { label: "Entries cancelled", tone: "ok", pill: "Not triggered" }
      : { label: "Entries cancelled", tone: "warn", pill: `${risk.cancelled_entries} cancelled`, detail: "the bar opened at or below the planned stop" },
    risk.killed
      ? { label: "Kill switch", tone: "bad", pill: "ON", detail: risk.kill_reason }
      : { label: "Kill switch", tone: "ok", pill: "Not triggered" },
  ];
  return (
    <section className="card" aria-label="Risk events">
      <h2 className="mb-3 text-xl">Risk events</h2>
      <dl className="space-y-3 text-sm">
        {rows.map((r) => (
          <div key={r.label} className="flex flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
            <dt className="w-44 shrink-0 font-medium text-ink-700">{r.label}</dt>
            <dd className="flex flex-wrap items-center gap-2">
              <Pill tone={r.tone}>{r.pill}</Pill>
              {r.detail ? <span className={r.tone === "bad" ? "text-loss" : "text-ink-500"}>{r.detail}</span> : null}
            </dd>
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
      {total === 0 ? (
        <p className="flex items-center gap-2 text-sm text-forest-800">
          <span aria-hidden className="flex h-5 w-5 items-center justify-center rounded-full bg-forest-50 text-xs font-bold ring-1 ring-forest-300/70">✓</span>
          No data-quality warnings.
        </p>
      ) : null}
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
