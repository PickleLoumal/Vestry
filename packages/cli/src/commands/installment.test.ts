import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import yargs from "yargs";

import { registerInstallmentCommands } from "./installment";

async function invoke(t: TestContext, args: string[], responses: unknown[]) {
  const requests: { method: string; url: URL; body: unknown }[] = [];
  t.mock.method(globalThis, "fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = new Request(input, init);
    const body = await request.text();
    requests.push({ method: request.method, url: new URL(request.url), body: body ? JSON.parse(body) : null });
    assert.ok(responses.length, "Unexpected HTTP request");
    return new Response(JSON.stringify(responses.shift()), {
      status: 200, headers: { "content-type": "application/json" },
    });
  });
  const parser = registerInstallmentCommands(yargs([])
    .option("api-url", { type: "string" })
    .option("token", { type: "string" })
    .strict().exitProcess(false));
  const stdout = t.mock.method(process.stdout, "write", () => true);
  try {
    await parser.parseAsync([
      ...args, "--api-url", "https://fixture.invalid", "--token", "isolated-cli-test",
    ]);
  } finally {
    stdout.mock.restore();
  }
  assert.equal(responses.length, 0);
  return requests;
}

test("create sends one canonical contract without rounding or ledger discovery", async (t) => {
  const requests = await invoke(t, [
    "installment", "create", "--name", "TV", "--amount-basis", "principal_total",
    "--amount", "9007199254740993.12", "--installments-total", "12",
    "--start-date", "2026-12-15", "--adjustment-date", "2026-11-15",
    "--account-id", "card", "--source-transaction-id", "purchase",
    "--idempotency-key", "conversion-once", "--auto-post",
  ], [{ id: "plan" }]);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, "POST");
  assert.equal(requests[0].url.pathname, "/installments");
  assert.deepEqual(requests[0].body, {
    name: "TV", amount_basis: "principal_total", amount: "9007199254740993.12",
    fee_basis: "none", installments_total: 12, installments_paid: 0,
    frequency: "monthly", start_date: "2026-12-15", adjustment_date: "2026-11-15",
    account_id: "card", source_transaction_id: "purchase", currency: "HKD",
    auto_post: true, exclude_from_budget: false, exclude_from_ei: false,
    idempotency_key: "conversion-once",
  });
});

test("pay sends the occurrence identity without editing the schedule", async (t) => {
  const requests = await invoke(t, [
    "installment", "pay", "plan", "--expected-payment-number", "1",
    "--idempotency-key", "payment-once", "--payment-date", "2026-12-15",
  ], [{ installment: { id: "plan" } }]);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url.pathname, "/installments/plan/pay");
  assert.deepEqual(requests[0].body, {
    expected_payment_number: 1, idempotency_key: "payment-once", payment_date: "2026-12-15",
  });
});

for (const deleteGenerated of [false, true]) {
  test(`delete sends the preview snapshot and transaction choice ${deleteGenerated}`, async (t) => {
    const snapshot = "a".repeat(64);
    const requests = await invoke(t, [
      "installment", "delete", "plan", "--yes",
      ...(deleteGenerated ? ["--delete-generated-transactions"] : []),
    ], [{ snapshot, transactions: [{ id: "charge" }] }, { success: true }]);
    assert.deepEqual(requests.map((r) => [r.method, r.url.pathname]), [
      ["GET", "/installments/plan/delete-preview"], ["DELETE", "/installments/plan"],
    ]);
    assert.deepEqual(requests[1].body, {
      expected_snapshot: snapshot, delete_generated_transactions: deleteGenerated,
    });
  });
}

test("list uses the authenticated ledger without an ignored ledger query", async (t) => {
  const requests = await invoke(t, ["installment", "list", "--active-only"], [{ items: [] }]);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url.search, "?active_only=true");
});
