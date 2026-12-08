# Vestry delivery baseline

## Chat activity titles

A ledger query has one action description in the conversation’s language. A live update, a saved conversation and a terminal receipt delivered before its start event must identify the same action. When the saved call has no description, use a short query subject. Keep dates, filters, aggregation and results in the disclosure.

The receipt determines the outcome. An empty successful query can report zero matches. Failed calls, unexecuted writes, interrupted commands and calls with an unknown outcome retain their respective status. Group headings reflect every member’s outcome. Attachment and worksheet details identify the source actually read.

The desktop beta quality gate runs the timeline regressions through `npm run test:desktop-release --prefix frontend`. The packaged runtime gate exercises title transport with `tests/test_model_tool_loop.py::test_model_activity_title_follows_its_tool_call_only`. Both gates must pass for a new build. A resumed notarization uses the already built artifact.
