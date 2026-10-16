import assert from "node:assert/strict";
import { test } from "node:test";
import { isActiveFolder, isActivePath } from "../app/lib/page-tree-state.ts";

test("active folders include explicitly listed index pages and nested descendants", () => {
  const tree = {
    type: "folder",
    name: "Ledger",
    children: [
      { type: "separator", name: "Accounts" },
      {
        type: "folder",
        name: "Accounts",
        children: [
          { type: "page", name: "Overview", url: "/docs/ledger/accounts" },
          {
            type: "page",
            name: "History",
            url: "/docs/ledger/accounts/history",
          },
        ],
      },
    ],
  };
  assert.equal(isActiveFolder(tree, "/docs/ledger/accounts"), true);
  assert.equal(isActiveFolder(tree, "/docs/ledger/accounts/history/"), true);
  assert.equal(isActiveFolder(tree, "/docs/ledger/accounts-extra"), false);
  assert.equal(isActiveFolder(tree, "/docs/reference/navigation"), false);
});

test("a folder index also identifies the current page without children", () => {
  assert.equal(
    isActiveFolder(
      {
        type: "folder",
        name: "A",
        index: { type: "page", name: "A", url: "/docs/a" },
        children: [],
      },
      "/docs/a",
    ),
    true,
  );
  assert.equal(isActivePath("/docs/a/", "/docs/a"), true);
  assert.equal(isActivePath("/", "/docs"), false);
});
