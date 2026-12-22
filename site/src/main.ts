/**
 * Renders the project site from data/summary.json (written by `python -m retainiq.recommendations`)
 * and drives the outreach savings calculator. All modelling happens in Python; this file only
 * displays results and runs the cost formula in ./calc.ts.
 */
import { estimate, formatMoney, type CapacityRow } from "./calc.js";

interface Recommendation {
  key: string;
  title: string;
  employees: number;
  leavers: number;
  savings_low: number;
  savings_mid: number;
  savings_high: number;
  program_cost: number | null;
  net_mid?: number;
  break_even_retained: number | null;
  action: string;
  evidence: string;
  caveat: string;
}

interface Summary {
  kpis: { headcount: number; leavers: number; attrition_rate: number; leaver_annual_salary: number;
          holdout_roc_auc: number; auc_target: number };
  recommendations: Recommendation[];
  combined: { leavers: number; savings_low: number; savings_mid: number; savings_high: number };
  capacity: CapacityRow[];
  assumptions: { replacement_pct: number };
}

const $ = <T extends HTMLElement>(id: string): T => {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el as T;
};

const pct = (v: number, digits = 0): string => `${(v * 100).toFixed(digits)}%`;

function el(tag: string, cls: string, text?: string): HTMLElement {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function kpi(label: string, value: string, sub: string): HTMLElement {
  const box = el("div", "kpi");
  box.append(el("p", "label", label), el("p", "value", value), el("p", "sub", sub));
  return box;
}

function renderKpis(s: Summary): void {
  const k = s.kpis;
  const missedBy = (k.auc_target - k.holdout_roc_auc).toFixed(4);
  $("kpis").replaceChildren(
    kpi("Employees", k.headcount.toLocaleString("en-US"), "one snapshot"),
    kpi("Attrition", pct(k.attrition_rate, 1), `${k.leavers} people left`),
    kpi("Replacement cost", formatMoney(k.leaver_annual_salary * s.assumptions.replacement_pct),
        "a year, at half a salary each"),
    kpi("Model ROC-AUC", k.holdout_roc_auc.toFixed(4),
        `target ${k.auc_target.toFixed(2)}: missed by ${missedBy}`),
  );
}

function renderRecs(s: Summary): void {
  const max = Math.max(...s.recommendations.map((r) => r.savings_high));
  const cards = s.recommendations.map((r, i) => {
    const card = el("article", "rec");
    card.append(el("h3", "", `${i + 1}. ${r.title}`));
    card.append(el("p", "meta", `Reaches ${r.employees} employees, ${r.leavers} of the leavers`));
    card.append(el("p", "", r.action));

    const range = el("div", "range");
    range.setAttribute("role", "img");
    range.setAttribute("aria-label",
      `Estimated savings ${formatMoney(r.savings_low)} to ${formatMoney(r.savings_high)}, ${formatMoney(r.savings_mid)} at 20% retained`);
    const span = el("div", "span");
    span.style.left = `${(r.savings_low / max) * 100}%`;
    span.style.width = `${((r.savings_high - r.savings_low) / max) * 100}%`;
    const mid = el("div", "mid");
    mid.style.left = `${(r.savings_mid / max) * 100}%`;
    mid.title = `${formatMoney(r.savings_mid)} a year at 20% retained`;
    range.append(el("div", "track"), span, mid);

    const labels = el("div", "range-labels");
    const midLabel = el("span", "");
    midLabel.append(el("strong", "", formatMoney(r.savings_mid)), document.createTextNode(" a year"));
    labels.append(el("span", "", `10%: ${formatMoney(r.savings_low)}`), midLabel,
                  el("span", "", `30%: ${formatMoney(r.savings_high)}`));
    card.append(range, labels);

    if (r.program_cost !== null && r.net_mid !== undefined && r.break_even_retained !== null) {
      card.append(el("p", "evidence",
        `Net ${formatMoney(r.net_mid)} after ${formatMoney(r.program_cost)} of manager time. ` +
        `Pays for itself if ${pct(r.break_even_retained, 1)} of reached leavers stay.`));
    }
    card.append(el("p", "evidence", r.evidence), el("p", "caveat", r.caveat));
    return card;
  });
  $("recs").replaceChildren(...cards);

  const c = s.combined;
  const total = s.recommendations.reduce((sum, r) => sum + r.savings_mid, 0);
  $("combined").textContent =
    `The groups overlap, so the savings don't add up (${formatMoney(total)}). Counting each of the ${c.leavers} ` +
    `leavers once, the three together are worth about ${formatMoney(c.savings_mid)} a year ` +
    `(${formatMoney(c.savings_low)}–${formatMoney(c.savings_high)}).`;
}

function setupCalculator(s: Summary): void {
  const capacity = $<HTMLSelectElement>("in-capacity");
  for (const row of s.capacity) {
    const option = new Option(`Top ${row.pct}% (${row.flagged} people)`, String(row.pct), false, row.pct === 20);
    capacity.add(option);
  }
  const replacement = $<HTMLInputElement>("in-replacement");
  const retained = $<HTMLInputElement>("in-retained");
  const cost = $<HTMLInputElement>("in-cost");

  const update = (): void => {
    $("out-replacement").textContent = `${replacement.value}%`;
    $("out-retained").textContent = `${retained.value}%`;
    const out = estimate(s.capacity, {
      capacityPct: Number(capacity.value),
      replacementPct: Number(replacement.value) / 100,
      retainedShare: Number(retained.value) / 100,
      costPerConversation: Math.max(0, Number(cost.value) || 0),
    });
    const verdict = el("p", `verdict ${out.net >= 0 ? "good" : "bad"}`,
      `Pays for itself if at least ${pct(out.breakEvenShare, 1)} of reached leavers stay. ` +
      `At ${retained.value}%, it ${out.net >= 0 ? "does" : "does not"}.`);
    $("calc-results").replaceChildren(
      kpi("Leavers reached", `${out.leaversReached}`, `of ${s.kpis.leavers}`),
      kpi("Expected to stay", out.expectedRetained.toFixed(1), "people a year"),
      kpi("Savings", formatMoney(out.savings), "replacement cost avoided"),
      kpi("Program cost", formatMoney(out.programCost), `${out.flagged} conversations`),
      kpi("Net", formatMoney(out.net), "savings minus cost"),
      verdict,
    );
  };
  for (const input of [capacity, replacement, retained, cost]) input.addEventListener("input", update);
  update();
}

async function main(): Promise<void> {
  try {
    const response = await fetch("data/summary.json");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const summary = (await response.json()) as Summary;
    renderKpis(summary);
    renderRecs(summary);
    setupCalculator(summary);
  } catch (err) {
    $("kpis").replaceChildren(el("p", "loading", `Could not load the figures (${String(err)}).`));
  }
}

void main();
