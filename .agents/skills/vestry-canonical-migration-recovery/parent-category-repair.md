# Parent-category repair for Vestry 0.2.4

Use this path for:

```text
VESTRY_DESKTOP_FATAL stage=migrations
canonical transaction migration refused:
<n> parent categories are assigned to transactions; map them to leaves first
```

## Why it fails

The canonical transaction migration requires every transaction category to be
a leaf. A parent is a grouping node, so keeping it directly on a transaction
would make category ownership and later aggregation ambiguous. The migration
fails before changing the database.

## Inventory query shape

Read the actual schema first. The inventory must produce, at minimum:

- parent category ID, name, type, path, and ledger ID;
- every existing descendant leaf with its ID and full path;
- every affected transaction's stable ID, date, description, amount, currency,
  account, source identity, subscription/installment relationship, and current
  Journal/category projection;
- category references in Journal/Postings, budgets, subscriptions,
  installments, proposal snapshots, automations, and persisted JSON metadata.

Use IDs and paths, not flat category names. Duplicate leaf names may exist under
different parents.

## Build the mapping

Classify each transaction:

1. **Deterministic** — a durable source identity or existing related object
   already points to exactly one leaf.
2. **Strongly evidenced** — repeated same-merchant/source history consistently
   uses one leaf, with no conflicting examples.
3. **Ambiguous** — description, merchant text, or account alone permits more
   than one leaf.

Present all mappings to the user. Clearly label evidence level. The user must
approve every mapping, including deterministic batches.

Do not:

- create or use `父分类 / 未分类` unless the user explicitly chooses it after
  seeing existing leaves;
- map solely from merchant-name intuition;
- move a transaction outside the current parent subtree without explicit
  approval;
- change amount, currency, account, date, or source identity;
- force parent-level budgets into one leaf. Parent budgets remain aggregation
  policies unless the active schema requires a separate migration.

## Apply consistently

Read the current canonical write/projection code and update every representation
owned by that contract. Depending on the exact revision, this may include the
legacy transaction row, current Journal/category projection, Postings, related
subscription/installment defaults, proposal snapshots, or source metadata.
Never update extra surfaces merely because they contain similar text.

Guard the live transaction with:

- expected pre-migration revision;
- exact parent and leaf IDs;
- exact affected transaction ID set and count;
- expected current category IDs;
- proof every target is a leaf in the same ledger and category type;
- exact update counts;
- postcondition: zero transactions point at any category with children;
- postcondition: amounts, currencies, accounts, dates, Journals, and source
  identities are unchanged except for approved category projections.

## Required user-facing table

```text
Transaction ID | Date | Description | Amount | Current parent path |
Proposed leaf path | Evidence | Related objects | Approval
```

After the mapping succeeds in the clone, run the entire migration through head.
Do not declare the 0.2.4 startup fixed until the packaged sidecar also starts.
