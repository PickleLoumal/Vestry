import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import test from "node:test";
import {
  retiredDocsDestination,
  retiredLearnDestination,
} from "../app/lib/retired-routes.ts";

test("retired manual CSV guides lead to current statement review", () => {
  for (const suffix of [
    "",
    "/prepare-and-upload",
    "/map-columns",
    "/accounts-and-categories",
    "/review-workspace",
    "/intelligence-resolve",
    "/import-and-recover",
  ])
    assert.equal(
      retiredDocsDestination(`ledger/csv-imports${suffix}`),
      "/docs/vestry-intelligence/statement-review",
    );
});

test("retired Dream links lead to current Memory guides", () => {
  assert.equal(
    retiredDocsDestination("vestry-intelligence/dream/"),
    "/docs/vestry-intelligence/memory",
  );
  assert.equal(
    retiredLearnDestination("start-with-dream"),
    "/learn/build-useful-memory",
  );
});

test("unknown and current URLs are not captured by legacy redirects", () => {
  assert.equal(retiredDocsDestination("ledger/csv-imports/missing"), undefined);
  assert.equal(retiredDocsDestination("vestry-intelligence/memory"), undefined);
  assert.equal(retiredLearnDestination("build-useful-memory"), undefined);
});

test("retired manuals are absent from the published content collection", () => {
  assert.equal(
    existsSync(
      new URL("../content/docs/vestry-intelligence/dream.mdx", import.meta.url),
    ),
    false,
  );
  assert.equal(
    existsSync(
      new URL("../content/docs/ledger/csv-imports/index.mdx", import.meta.url),
    ),
    false,
  );
  const learn = readFileSync(
    new URL("../app/lib/learn.ts", import.meta.url),
    "utf8",
  );
  assert.equal(learn.includes('title: "Start with DREAM"'), false);
  assert.equal(learn.includes('slug: "build-useful-memory"'), true);
});

test("Mission is excluded from public guides with a safe legacy redirect", () => {
  assert.equal(
    retiredDocsDestination("vestry-intelligence/financial-missions"),
    "/docs/vestry-intelligence/overview",
  );
  assert.equal(
    existsSync(
      new URL(
        "../content/docs/vestry-intelligence/financial-missions.mdx",
        import.meta.url,
      ),
    ),
    false,
  );
});
