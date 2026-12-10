import { joinSymbols, parseIntList } from "../lib/form";
import { Field } from "./Fields";

export interface OosForm {
  train_start: string;
  train_end: string;
  test_start: string;
  test_end: string;
  shorts: string; // text typed by the user, parsed when the run starts
  longs: string;
}

export interface OutOfSamplePanelProps {
  form: OosForm;
  symbols: string[];
  loading: boolean;
  downloading: boolean;
  onForm: (patch: Partial<OosForm>) => void;
  onRun: () => void;
  onDownload: () => void;
  demo?: boolean; // the public demo cannot download
}

export function oosGridText(numbers: number[]): string {
  return joinSymbols(numbers.map(String));
}

export function OutOfSamplePanel(p: OutOfSamplePanelProps) {
  const date = (key: keyof OosForm) => (
    <input className="field-input" type="date" value={p.form[key]} onChange={(e) => p.onForm({ [key]: e.target.value })} />
  );
  const shorts = parseIntList(p.form.shorts);
  const longs = parseIntList(p.form.longs);
  return (
    <form
      className="card space-y-4"
      aria-label="Out-of-sample settings"
      onSubmit={(e) => {
        e.preventDefault();
        p.onRun();
      }}
    >
      <div>
        <h2 className="text-2xl">Out-of-sample check</h2>
        <p className="text-sm text-ink-500">
          Pick the moving-average windows on one period, then test the winner, untouched, on a later one. The best of many tries is
          usually too optimistic; only data the choice never saw says how good it really is.
        </p>
        <p className="mt-1 text-xs text-ink-500">
          Symbols and risk settings come from the sidebar ({p.symbols.join(", ") || "no symbols yet"}).
        </p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Training start">{date("train_start")}</Field>
        <Field label="Training end (exclusive)">{date("train_end")}</Field>
        <Field label="Test start" hint="Must be on or after the training end.">{date("test_start")}</Field>
        <Field label="Test end (exclusive)">{date("test_end")}</Field>
        <Field label="Short windows" hint={`${shorts.length} value(s): ${shorts.join(", ") || "none"}`}>
          <input className="field-input" value={p.form.shorts} onChange={(e) => p.onForm({ shorts: e.target.value })} />
        </Field>
        <Field label="Long windows" hint={`${longs.length} value(s): ${longs.join(", ") || "none"}`}>
          <input className="field-input" value={p.form.longs} onChange={(e) => p.onForm({ longs: e.target.value })} />
        </Field>
      </div>
      <div className="flex flex-wrap gap-3">
        <button
          type="submit"
          disabled={p.loading}
          aria-busy={p.loading}
          className="rounded-xl bg-forest-800 px-4 py-2.5 text-sm font-semibold text-ivory-50 shadow-card hover:bg-forest-700 disabled:cursor-wait disabled:opacity-70"
        >
          {p.loading ? "Running the grid…" : "Run out-of-sample check"}
        </button>
        {p.demo ? null : (
          <button
            type="button"
            onClick={p.onDownload}
            disabled={p.downloading}
            className="rounded-xl border border-forest-600 px-3 py-2 text-sm font-medium text-forest-700 hover:bg-forest-50 disabled:opacity-60"
          >
            {p.downloading ? "Downloading…" : "Download data for the whole span"}
          </button>
        )}
      </div>
    </form>
  );
}
