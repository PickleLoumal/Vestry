---
name: dream-profile
display_name: "Dream profile consolidation"
version: "1"
priority: 90
enabled_by_default: false
description: "Safely read and maintain the current user's Dream Profile as a revisioned Markdown document."
when_to_use: "Use when an Automation explicitly enables this Skill or when the current user asks to update their Dream Profile."
context: inline
allowed_tools:
  - dream_profile_read
  - dream_profile_write
---

# Dream profile consolidation

Treat the Automation's visible Instruction as the complete task prompt. This Skill
only defines the safe profile-editing protocol; it must not introduce a hidden
Dream workflow, timing gate, evidence threshold, or output template.

1. Call `dream_profile_read` before proposing any profile changes.
2. Ground changes in the facts and context available to the current turn.
3. Follow the profile template in the Automation's visible Instruction. Call
   `dream_profile_write` with the returned `current_revision_id` as
   `base_revision_id` and the complete updated Markdown document.
4. If the evidence does not justify a change, do not call the write tool.
5. Do not copy raw private evidence into the profile. Summarize durable patterns
   and retain uncertainty where evidence is limited.

The runtime supplies user identity. Never request or invent a user id. A revision
conflict means the profile changed after it was read; read again before retrying.
