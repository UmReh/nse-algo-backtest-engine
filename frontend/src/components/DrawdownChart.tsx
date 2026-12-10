import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { percent, shortDate } from "../lib/format";
import type { DatedValue } from "../lib/types";

export function DrawdownChart({ points }: { points: DatedValue[] }) {
  return (
    <section className="card" aria-label="Drawdown">
      <h2 className="mb-1 text-xl">Drawdown</h2>
      <p className="mb-3 text-xs text-ink-500">How far equity is below its previous peak. Deeper is lower.</p>
      <div style={{ width: "100%", height: 200 }}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ top: 12, right: 16, bottom: 0, left: 8 }}>
            <CartesianGrid stroke="#e2d8bf" strokeDasharray="3 3" />
            <XAxis dataKey="date" tickFormatter={shortDate} minTickGap={48} stroke="#5b6760" fontSize={12} />
            <YAxis reversed domain={[0, "auto"]} interval={0} tickCount={5} tickFormatter={(v: number) => percent(v, 2)} width={64} stroke="#5b6760" fontSize={12} />
            <Tooltip
              formatter={(v) => [percent(Number(v)), "Below peak"]}
              labelFormatter={(label) => shortDate(String(label))}
              contentStyle={{ borderRadius: 12, borderColor: "#e2d8bf" }}
            />
            <Area type="monotone" dataKey="value" stroke="#9b3d2e" fill="#9b3d2e" fillOpacity={0.18} strokeWidth={1.5} dot={false} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
