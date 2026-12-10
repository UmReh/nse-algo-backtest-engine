import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { money, moneyWhole, shortDate } from "../lib/format";
import { niceTicks } from "../lib/chart";
import type { DatedValue } from "../lib/types";

export function EquityChart({ points, startingCash }: { points: DatedValue[]; startingCash: number }) {
  const values = [startingCash, ...points.map((p) => p.value)];
  const ticks = niceTicks(Math.min(...values), Math.max(...values));
  return (
    <section className="card" aria-label="Equity curve">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="text-xl">Equity</h2>
        <span className="text-xs text-ink-500">Dashed line: starting cash {money(startingCash)}</span>
      </div>
      <div style={{ width: "100%", height: 280 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
            <CartesianGrid stroke="#efe8d6" />
            <XAxis dataKey="date" tickFormatter={shortDate} minTickGap={48} stroke="#5b6760" fontSize={12} />
            <YAxis
              domain={[ticks[0] ?? 0, ticks[ticks.length - 1] ?? 1]}
              ticks={ticks}
              tickFormatter={(v: number) => moneyWhole(v)}
              width={84}
              stroke="#5b6760"
              fontSize={12}
            />
            <ReferenceLine y={startingCash} stroke="#5b6760" strokeDasharray="5 4" strokeOpacity={0.7} />
            <Tooltip
              formatter={(v) => [money(Number(v)), "Equity"]}
              labelFormatter={(label) => shortDate(String(label))}
              contentStyle={{ borderRadius: 12, borderColor: "#e2d8bf", fontSize: 12 }}
            />
            <Line type="monotone" dataKey="value" stroke="#174631" strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
