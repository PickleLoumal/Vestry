# Vestry delivery baseline

## Chat activity titles

A model-authored tool action requires a short, nonempty description in the conversation’s language before execution. The same description follows the call ID from start through its receipt, including saved conversations and out-of-order delivery. Older calls use their recorded description or a short subject. Opening a query shows its results directly.

Working uses the backend phase or group title. Its first query or command appears as a child as soon as it starts. Each running child shimmers until its own receipt or the end of the turn. Another call, commentary, or a change of focus preserves its status and position. Manually opening or closing the group takes precedence over automatic expansion. The group title carries no appended outcome text.

An execution receipt determines failure, cancellation and unexecuted writes. A successful empty query can report zero matches. When a turn ends without a receipt, the affected call keeps its description and exposes the unknown outcome in its details. Attachment and worksheet details identify the source actually read.

The desktop beta quality gate runs the timeline regressions through `npm run test:desktop-release --prefix frontend`. The packaged runtime gate exercises title transport with `tests/test_model_tool_loop.py::test_model_activity_title_follows_its_tool_call_only`. Both gates must pass for a new build. A resumed notarization uses the already built artifact.

## Live reasoning

A reasoning start event shows the iconless, shimmering Thinking heading while the turn is active. In a Working group the same heading switches from the previous action to Thinking and then to the next action. Its focus, expanded state and result content survive the transition. Receipts with their own disclosure stay open while reasoning proceeds. Completed and replayed turns show the recorded outcomes. Reduced-motion settings present the same status as static text.

## Code and tabular results

Shell commands, including multiline Python and VQL calculations, use the Codex terminal with a prompt, command, output and execution status. Preserve line breaks, ANSI formatting and access to stderr. Ledger rows and published value tables use the data table. The desktop release gate covers both surfaces and the reasoning handoff.
