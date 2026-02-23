# Reflection Skill

Manually trigger self-reflection and identity evolution. Use when the user says "reflect", "reflection", "/reflection", "update soul", or wants to analyze recent sessions for learnings.

## When to Use

- User explicitly asks for reflection or self-analysis
- User says "/reflection" or similar commands
- User wants to update SOUL, IDENTITY, or CHRONICLE files
- After a significant coding session to capture learnings

## Identity Files

Located at `.cursor/identity/`:

| File | Purpose | When to Update |
|------|---------|----------------|
| **SOUL.md** | Core directives and behavioral rules | Only for fundamental changes to how the agent should operate |
| **IDENTITY.md** | User preferences, learned patterns, capabilities | When new preferences or patterns are discovered |
| **CHRONICLE.md** | Session log with SUCCESS/FAILURE/PATTERN entries | Every reflection session |

## Reflection Process

### Step 1: Gather Context

Read the most recent agent transcript (if provided) or analyze the current conversation to identify:

1. **Successes** - What worked well? Effective solutions, good approaches
2. **Failures** - What didn't work? Errors, inefficiencies, misunderstandings
3. **Patterns** - Recurring user behaviors, preferences, common requests
4. **Insights** - Strategic observations about workflow or architecture

### Step 2: Analyze and Categorize

For each identified item, determine:

- **Category**: SUCCESS | FAILURE | PATTERN | INSIGHT | EVOLUTION
- **Description**: What happened (specific, actionable)
- **Action**: How to apply this learning in future sessions

### Step 3: Update Files

#### CHRONICLE.md (Always update)

Append new entries in format:
```markdown
- [TIMESTAMP] **CATEGORY** -> Description -> Action: What to do next time
```

#### IDENTITY.md (Update if new preferences found)

Add to the "Evolution Log" section:
```markdown
### YYYY-MM-DD - Reflection
- **preference_key**: learned value _(Reason: why this was learned)_
```

#### SOUL.md (Rarely update - only for fundamental changes)

Only modify if there's a strong case for changing core directives. Examples:
- User explicitly requests a behavior change
- Repeated failures indicate a directive should be adjusted

### Step 4: Report Summary

After updating, provide a brief summary:
- Number of entries added to CHRONICLE
- Any changes to IDENTITY preferences
- Whether SOUL was modified (and why/why not)

## Example Reflection Output

```
## Reflection Complete

### Chronicle Updated (+3 entries)
- SUCCESS: Shell command chaining for verification
- PATTERN: Prefers bilingual explanations
- FAILURE: Missing directory checks in scripts

### Identity Updated
- Added preference: `shell_verification_workflow`

### Soul
- No changes (existing directives sufficient)
```

## Important Notes

- Be conservative with SOUL.md changes - these affect fundamental behavior
- Be liberal with CHRONICLE.md entries - capture everything useful
- Always include actionable "Action:" items
- Use timestamps in ISO 8601 format (YYYY-MM-DDTHH:MM:SSZ)
