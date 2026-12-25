import assert from "node:assert/strict";
import test from "node:test";

import { describeAction, describeWhen, KINDS, POWER } from "../../frontend/js/actions.js";

test("a date is shown in words, because 05/01 is easy to misread", () => {
  assert.equal(describeWhen({ date: "2027-01-05" }), "Tuesday 5 January 2027");
  assert.equal(
    describeWhen({ date: "2026-12-29", time: "15:00", minutes: "30" }), "Tuesday 29 December 2026, 15:00 to 15:30",
  );
  assert.equal(
    describeWhen({ date: "2026-12-31", time: "23:30", minutes: "60" }),
    "Thursday 31 December 2026, 23:30 to 00:30 the next day",
  );
});

test("an incomplete date is shown as far as it goes", () => {
  assert.equal(describeWhen({ date: "", time: "15:00", minutes: "30" }), "");
  assert.equal(describeWhen({ date: "nonsense", time: "", minutes: "" }), "");
  assert.equal(describeWhen({ date: "2026-12-29", time: "15:00", minutes: "" }), "Tuesday 29 December 2026, 15:00");
});

test("each action fits on one line", () => {
  assert.equal(describeAction({ kind: "email", fields: { to: "asha@example.com", subject: "Late" } }), "Late, to asha@example.com");
  assert.equal(describeAction({ kind: "row", fields: { date: "2026-12-24", text: "Tea", amount: "" } }), "Tea");
  assert.equal(describeAction({ kind: "row", fields: { date: "2026-12-24", text: "Tea", amount: "90" } }), "Tea, 90");
  assert.equal(describeAction({ kind: "computer", fields: { command: "shut down" } }), "Shut down");
});

test("every kind has the texts that its card needs", () => {
  for (const kind of Object.values(KINDS)) {
    for (const text of [kind.name, kind.button, kind.sending, kind.done, kind.example, kind.whereToLook]) assert.ok(text);
    assert.ok(kind.fields.length >= 3 || kind === KINDS.computer);
  }
  assert.deepEqual(Object.keys(POWER), ["sleep", "restart", "shut down"]);
  for (const { button, advice } of Object.values(POWER)) assert.ok(button && advice);
});
