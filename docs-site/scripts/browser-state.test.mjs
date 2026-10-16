import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import {
  createSearchSelectionStore,
  readBrowserState,
  textMatchOffsets,
  writeBrowserState,
} from "../app/lib/browser-state.ts";

const origin = "https://vestry-docs.vercel.app";
const key = "vestry:docs-search-selection";
let saved;

beforeEach(() => {
  saved = new Map();
  const storage = {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, value),
    removeItem: (key) => saved.delete(key),
  };
  globalThis.window = { localStorage: storage, sessionStorage: storage };
});
afterEach(() => {
  delete globalThis.window;
});

test("preferences read and write without requiring storage", () => {
  writeBrowserState("width", "280");
  assert.equal(readBrowserState("width"), "280");
  writeBrowserState("width", null);
  assert.equal(readBrowserState("width"), null);
  delete globalThis.window;
  assert.equal(readBrowserState("width"), null);
  assert.doesNotThrow(() => writeBrowserState("width", "280"));
});

test("blocked storage getters preserve the same-tab search selection", () => {
  for (const kind of ["sessionStorage", "localStorage"]) {
    Object.defineProperty(window, kind, {
      get() {
        throw new Error("SecurityError");
      },
    });
  }
  assert.equal(readBrowserState("width"), null);
  assert.doesNotThrow(() => writeBrowserState("width", "280"));
  const store = createSearchSelectionStore();
  store.write(
    { terms: ["Memory"], url: "/docs/vestry-intelligence/memory" },
    origin,
  );
  assert.equal(store.read(origin).terms[0], "Memory");
});

test("quota and removal errors do not block selection state transitions", () => {
  window.sessionStorage.setItem = () => {
    throw new Error("QuotaExceededError");
  };
  window.sessionStorage.removeItem = () => {
    throw new Error("SecurityError");
  };
  const store = createSearchSelectionStore();
  store.write({ terms: ["accounts"], url: "/docs/ledger/accounts" }, origin);
  assert.equal(store.read(origin).applied, false);
  store.write({ ...store.read(origin), applied: true }, origin);
  assert.equal(store.read(origin).applied, true);
  store.write(null, origin);
  assert.equal(store.read(origin), null);
});

test("valid selections survive a reload with their section and applied state", () => {
  const store = createSearchSelectionStore();
  store.write(
    {
      terms: ["forecast"],
      url: `${origin}/docs/ledger/accounts#history`,
      applied: true,
    },
    origin,
  );
  assert.deepEqual(createSearchSelectionStore().read(origin), {
    terms: ["forecast"],
    url: "/docs/ledger/accounts#history",
    applied: true,
  });
});

test("corrupt JSON and malformed stored shapes are discarded", () => {
  for (const value of [
    "{bad",
    "null",
    "true",
    "[]",
    '{"url":42,"terms":["abc"]}',
    '{"url":"/docs","terms":"abc"}',
  ]) {
    saved.set(key, value);
    assert.equal(createSearchSelectionStore().read(origin), null);
    assert.equal(saved.has(key), false);
  }
});

test("foreign and non-Docs destinations never become highlight targets", () => {
  for (const url of [
    "https://example.com/docs",
    "javascript:alert(1)",
    "/learn",
    "/docsite",
    "/docs/../../private",
    "http://[",
  ]) {
    const store = createSearchSelectionStore();
    store.write({ terms: ["test"], url }, origin);
    assert.equal(store.read(origin), null);
  }
});

test("stored terms are validated, bounded, and deduplicated", () => {
  const store = createSearchSelectionStore();
  store.write(
    {
      terms: [
        null,
        12,
        "a",
        "Memory",
        "Memory",
        "x".repeat(129),
        ...Array.from({ length: 30 }, (_, i) => `term${i}`),
      ],
      url: "/docs",
    },
    origin,
  );
  const selection = store.read(origin);
  assert.equal(selection.terms.length, 20);
  assert.equal(selection.terms[0], "Memory");
  assert.equal(new Set(selection.terms).size, 20);
});

test("matching returns original Unicode offsets and literal punctuation", () => {
  assert.deepEqual(
    [...textMatchOffsets("İx account ACCOUNT", "account")],
    [
      { start: 3, end: 10 },
      { start: 11, end: 18 },
    ],
  );
  assert.deepEqual(
    [...textMatchOffsets("a+b aab a+b", "a+b")],
    [
      { start: 0, end: 3 },
      { start: 8, end: 11 },
    ],
  );
  assert.deepEqual(
    [...textMatchOffsets("😀Memory", "Memory")],
    [{ start: 2, end: 8 }],
  );
  assert.deepEqual([...textMatchOffsets("anything", "")], []);
});
