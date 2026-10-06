The `october02_history_table.json` and `october02_payment_cadence.json` fixtures
contain selected, unchanged evidence records and their formula/source closure
from the saved runtime snapshots named in each fixture's `origin`. The Markdown
is an excerpt of the authored answer; `aliases` preserves the original `vN` to
immutable handle mapping after reducing the snapshot. No ledger or model is
called during replay.

The history sample tests that current-run numeric evidence is evaluated together
with its authored historical column and month row, without deciding the economic
claim through label matching. The payment sample tests the explicit `/月` outside
three value links whose canonical quantities represent dated occurrences.
