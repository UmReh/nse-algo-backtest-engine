// One-line explanations shown in the info tooltips. Plain words, one sentence each.

export const GLOSSARY = {
  sharpe: "Return per unit of day-to-day ups and downs, scaled to a year. Higher is better; below 0 means the strategy lost money on average.",
  maxDrawdown: "The biggest fall from a previous equity high to a later low.",
  exposure: "How much of the time you were invested: the share of days with a position open (and the average share of your equity in the market).",
  rMultiple: "Profit or loss as a multiple of what the stop-loss put at risk: -1R is a loss of exactly the plan, +2R is twice the plan.",
} as const;

export type GlossaryKey = keyof typeof GLOSSARY;
