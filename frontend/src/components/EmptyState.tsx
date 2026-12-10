/** Shown before the first run: what to do, in three steps. */
export function EmptyState() {
  return (
    <div className="card border border-dashed border-ivory-300 py-10 text-center sm:py-14">
      <svg aria-hidden viewBox="0 0 96 48" className="mx-auto mb-4 h-12 w-24">
        <g strokeWidth="2" strokeLinecap="round">
          <path d="M12 8v32M36 14v26M60 4v30M84 12v28" stroke="#80b094" />
          <rect x="7" y="16" width="10" height="16" rx="2" fill="#1f6b46" stroke="none" />
          <rect x="31" y="22" width="10" height="12" rx="2" fill="#9b3d2e" stroke="none" />
          <rect x="55" y="10" width="10" height="18" rx="2" fill="#1f6b46" stroke="none" />
          <rect x="79" y="18" width="10" height="14" rx="2" fill="#9b3d2e" stroke="none" />
        </g>
      </svg>
      <h2 className="mb-1 text-2xl">Ready when you are</h2>
      <p className="mx-auto mb-5 max-w-md text-sm text-ink-500">
        Nothing has run yet. The panel only displays what the engine returns.
      </p>
      <ol className="mx-auto max-w-sm space-y-2 text-left text-sm text-ink-700">
        {["Pick symbols and dates in Data (download them first if they are not stored).", "Adjust the strategy and risk settings, or keep the defaults.", "Press Run backtest at the bottom of the sidebar."].map((step, i) => (
          <li key={step} className="flex gap-3">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-forest-50 text-xs font-semibold text-forest-800 ring-1 ring-forest-200">{i + 1}</span>
            <span className="pt-0.5">{step}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
