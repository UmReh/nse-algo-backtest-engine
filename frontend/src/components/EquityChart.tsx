import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { money, moneyCompact, shortDate } from "../lib/format";
import type { DatedValue } from "../lib/types";

export function EquityChart({ points }: { points: DatedValue[] }) {
  return (
    <section className="card" aria-label="Equity curve">
      <h2 className="mb-3 text-xl">Equity</h2>
      <div style={{ width: "100%", height: 280 }}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
            <CartesianGrid stroke="#e2d8bf" strokeDasharray="3 3" />
            <XAxis dataKey="date" tickFormatter={shortDate} minTickGap={48} stroke="#5b6760" fontSize={12} />
            <YAxis domain={["auto", "auto"]} tickFormatter={(v: number) => moneyCompact(v)} width={64} stroke="#5b6760" fontSize={12} />
            <Tooltip
              formatter={(v) => [money(Number(v)), "Equity"]}
              labelFormatter={(label) => shortDate(String(label))}
              contentStyle={{ borderRadius: 12, borderColor: "#e2d8bf" }}
            />
            <Line type="monotone" dataKey="value" stroke="#174631" strokeWidth={2} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
