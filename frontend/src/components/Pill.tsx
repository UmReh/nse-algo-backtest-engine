import type { ReactNode } from "react";

const TONES = {
  ok: "bg-forest-50 text-forest-800 ring-forest-300/70",
  warn: "bg-amber-50 text-amber-800 ring-amber-300/80",
  bad: "bg-loss/10 text-loss ring-loss/40",
} as const;

/** A small status badge: green = nothing happened, amber = it happened, red = trading was stopped. */
export function Pill({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${TONES[tone]}`}>
      {children}
    </span>
  );
}
