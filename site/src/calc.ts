/**
 * Outreach savings calculator: the same model as retainiq.app_logic.program_estimate,
 * run in the browser on the pre-computed capacity table in data/summary.json.
 *
 * savings  = annual salary of reached leavers x replacement cost % x share retained
 * cost     = employees contacted x cost per conversation
 * break-even share retained = cost / (annual salary of reached leavers x replacement cost %)
 */

export interface CapacityRow {
  pct: number;
  flagged: number;
  leavers_reached: number;
  reached_annual_salary: number;
}

export interface Inputs {
  capacityPct: number;      // top X% of employees by risk
  replacementPct: number;   // replacement cost as a share of annual salary, e.g. 0.5
  retainedShare: number;    // share of reached leavers who stay because of the program, e.g. 0.2
  costPerConversation: number;
}

export interface Outcome {
  flagged: number;
  leaversReached: number;
  expectedRetained: number;
  savings: number;
  programCost: number;
  net: number;
  breakEvenShare: number;   // NaN when no leaver is reached
}

export function capacityRow(table: CapacityRow[], pct: number): CapacityRow {
  const row = table.find((r) => r.pct === pct);
  if (!row) {
    throw new Error(`no capacity row for top ${pct}%`);
  }
  return row;
}

export function estimate(table: CapacityRow[], inputs: Inputs): Outcome {
  const row = capacityRow(table, inputs.capacityPct);
  const reachedCost = row.reached_annual_salary * inputs.replacementPct;
  const savings = reachedCost * inputs.retainedShare;
  const programCost = row.flagged * inputs.costPerConversation;
  return {
    flagged: row.flagged,
    leaversReached: row.leavers_reached,
    expectedRetained: row.leavers_reached * inputs.retainedShare,
    savings,
    programCost,
    net: savings - programCost,
    breakEvenShare: reachedCost > 0 ? programCost / reachedCost : Number.NaN,
  };
}

/** Savings for a whole group's leavers (recommendations 1 and 3 have no known program cost). */
export function groupSavings(leaverAnnualSalary: number, replacementPct: number, retainedShare: number): number {
  return leaverAnnualSalary * replacementPct * retainedShare;
}

export function formatMoney(value: number): string {
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(2)}M`;
  if (abs >= 1e3) return `${sign}$${Math.round(abs / 1e3)}k`;
  return `${sign}$${Math.round(abs)}`;
}
