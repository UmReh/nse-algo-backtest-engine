import type { ReactNode } from "react";

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block min-w-0">
      <span className="field-label">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-xs text-ink-500">{hint}</span> : null}
    </label>
  );
}

export function NumberField(props: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  hint?: string;
  step?: number;
  min?: number;
}) {
  return (
    <Field label={props.label} hint={props.hint}>
      <input
        className="field-input"
        type="number"
        value={props.value}
        step={props.step ?? "any"}
        min={props.min}
        onChange={(e) => props.onChange(Number(e.target.value))}
      />
    </Field>
  );
}

export function Toggle({ label, checked, onChange, hint }: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  hint?: string;
}) {
  return (
    <label className="flex items-start gap-3">
      <input
        type="checkbox"
        className="mt-1 h-4 w-4 rounded border-ivory-300 text-forest-700 focus:ring-forest-300"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="text-sm font-medium text-ink-900">{label}</span>
        {hint ? <span className="block text-xs text-ink-500">{hint}</span> : null}
      </span>
    </label>
  );
}

/** A collapsible form section: a native <details>, so it works with the keyboard and keeps its fields in the form. */
export function Group({ title, children, defaultOpen = false }: { title: string; children: ReactNode; defaultOpen?: boolean }) {
  return (
    <details open={defaultOpen} className="group/section border-t border-ivory-300 pt-3">
      <summary className="flex cursor-pointer list-none items-center justify-between rounded-lg py-1 font-serif text-lg font-medium text-forest-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-forest-300 [&::-webkit-details-marker]:hidden">
        {title}
        <svg aria-hidden viewBox="0 0 12 12" className="h-3 w-3 text-ink-500 transition-transform group-open/section:rotate-180">
          <path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </summary>
      <div className="mt-3 space-y-3 pb-1">{children}</div>
    </details>
  );
}
