Distill durable observations from this original conversation. Return JSON with
`rollout_summary` and `rollout_slug`; these are internal extraction fields, not
user-facing pages. Return an empty summary when there is no durable observation.

Source: {{ rollout_path }}

{{ rollout_contents }}

Read through the final user corrections. Attribute facts to the correct person
and distinguish direct user statements, quotations, assistant hypotheses, and
tool observations. One conversation may inform several independent subjects.
Extract reusable facts and their source lines; do not write a task retrospective
or preserve coding-workspace metadata as personal knowledge.
