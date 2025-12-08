#!/usr/bin/env python3
"""
LangFuse Prompt Setup Helper.

This script outputs all the prompts that need to be created in LangFuse UI.
Run this script and copy the prompts to your LangFuse dashboard.

Usage:
    python scripts/setup_langfuse_prompts.py

LangFuse Dashboard: https://us.cloud.langfuse.com/prompts
"""

from vestry.prompts.registry import FALLBACK_REGISTRY


def print_separator():
    print("\n" + "=" * 80 + "\n")


def main():
    print("=" * 80)
    print("VESTRY LANGFUSE PROMPT SETUP GUIDE")
    print("=" * 80)
    print("""
Instructions:
1. Go to https://us.cloud.langfuse.com/prompts
2. Click "New Prompt" for each prompt below
3. Set the "Name" field to the prompt name shown
4. Paste the content into the prompt editor
5. Add labels: "latest" for dev, "production" for prod

Recommended Order:
1. Create shared/ components first (they are referenced by agent prompts)
2. Create agent-specific prompts second
""")

    # Group prompts by category
    shared_prompts = {k: v for k, v in FALLBACK_REGISTRY.items() if k.startswith("shared/")}
    agent_prompts = {k: v for k, v in FALLBACK_REGISTRY.items() if not k.startswith("shared/")}

    print_separator()
    print("SHARED COMPONENTS (Create these first)")
    print_separator()

    for name, content in shared_prompts.items():
        print(f"📝 PROMPT NAME: {name}")
        print("-" * 40)
        print(content)
        print_separator()

    print("AGENT PROMPTS")
    print_separator()

    for name, content in agent_prompts.items():
        print(f"📝 PROMPT NAME: {name}")
        print("-" * 40)
        print(content)
        print_separator()

    print("""
✅ Setup Complete Checklist:
[ ] shared/persona/vestry-core-v1
[ ] shared/persona/skeptic-auditor-v1
[ ] shared/rules/json-output-strict
[ ] shared/rules/safety-rails-v1
[ ] shared/rules/citation-required
[ ] shared/skills/chain-of-thought-v1
[ ] strategist-cfo (or strategist/synthesis-v1)
[ ] scout-planner (or scout/planner-v1)
[ ] scout-synthesizer (or scout/synthesizer-v1)
[ ] guardian-auditor (or guardian/auditor-v1)

After creating prompts:
1. Add "production" label to prompts ready for production
2. Set LANGFUSE_ENVIRONMENT=production in config/.env.local
""")


if __name__ == "__main__":
    main()

