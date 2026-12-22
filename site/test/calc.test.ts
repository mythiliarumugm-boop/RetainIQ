import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { estimate, formatMoney, groupSavings, type CapacityRow } from "../src/calc.js";

// The real payload written by `python -m retainiq.recommendations` (compiled tests run from dist/test/).
const summary = JSON.parse(readFileSync(new URL("../../data/summary.json", import.meta.url), "utf-8"));
const table: CapacityRow[] = summary.capacity;
const defaults = { capacityPct: 20, replacementPct: 0.5, retainedShare: 0.2, costPerConversation: 500 };

test("matches the Python cost model at the default inputs", () => {
  const out = estimate(table, defaults);
  const py = summary.recommendations.find((r: { key: string }) => r.key === "outreach");
  assert.equal(out.flagged, 295);
  assert.equal(out.leaversReached, 144);
  assert.ok(Math.abs(out.savings - py.savings_mid) < 0.01);
  assert.ok(Math.abs(out.net - py.net_mid) < 0.01);
  assert.ok(Math.abs(out.breakEvenShare - py.break_even_retained) < 1e-9);
});

test("net savings are exactly zero at the break-even share", () => {
  const be = estimate(table, defaults).breakEvenShare;
  assert.ok(Math.abs(estimate(table, { ...defaults, retainedShare: be }).net) < 1e-6);
});

test("zero retention loses the whole program cost", () => {
  const out = estimate(table, { ...defaults, retainedShare: 0 });
  assert.equal(out.net, -out.programCost);
});

test("wider outreach reaches more leavers", () => {
  const reached = [10, 20, 30].map((p) => estimate(table, { ...defaults, capacityPct: p }).leaversReached);
  assert.ok(reached[0] < reached[1] && reached[1] < reached[2]);
});

test("unknown capacity is an error, not a silent zero", () => {
  assert.throws(() => estimate(table, { ...defaults, capacityPct: 17 }));
});

test("group savings follow the stated formula", () => {
  const ot = summary.recommendations.find((r: { key: string }) => r.key === "overtime");
  const salary = summary.group_leaver_annual_salary.overtime;
  assert.ok(Math.abs(groupSavings(salary, 0.5, 0.2) - ot.savings_mid) < 0.01);
});

test("money formatting", () => {
  assert.equal(formatMoney(536790), "$537k");
  assert.equal(formatMoney(1505178), "$1.51M");
  assert.equal(formatMoney(-147500), "-$148k");
});
