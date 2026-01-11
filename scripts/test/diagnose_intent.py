#!/usr/bin/env python3
"""
Diagnose intent classification issues.

Usage:
    python scripts/test/diagnose_intent.py "Can I afford an iPhone?"
    python scripts/test/diagnose_intent.py  # Interactive mode
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from vestry.config import get_settings
from vestry.orchestrator.intent_classifier import get_intent_classifier


async def diagnose(query: str) -> None:
    """Diagnose intent classification for a query."""
    settings = get_settings()
    
    print("=" * 60)
    print("INTENT CLASSIFICATION DIAGNOSIS")
    print("=" * 60)
    
    # Check configuration
    print("\n[1] Configuration Check:")
    print(f"    Grok API Key configured: {bool(settings.grok_api_key)}")
    print(f"    Grok Model: {settings.grok_model}")
    
    # Initialize classifier
    classifier = get_intent_classifier()
    await classifier.initialize()
    
    print(f"\n[2] Classifier State:")
    print(f"    Initialized: {classifier._initialized}")
    print(f"    Using LLM: {classifier._use_llm}")
    print(f"    LLM Client available: {classifier._llm_client is not None}")
    print(f"    Example count: {len(classifier._examples)}")
    
    # Classify the query
    print(f"\n[3] Classifying query: '{query}'")
    result = await classifier.classify(query, min_confidence=0.5)
    
    print(f"\n[4] Classification Result:")
    print(f"    Intent Code: {result.intent.code}")
    print(f"    Intent Domain: {result.intent.domain.value}")
    print(f"    Confidence: {result.confidence:.4f}")
    print(f"    Matched Example: {result.matched_example}")
    print(f"    Required Agents: {result.intent.required_agents}")
    print(f"    Output Schema: {result.intent.output_schema}")
    
    print("\n" + "=" * 60)
    
    # Diagnosis
    print("\n[DIAGNOSIS]")
    if result.confidence < 0.5:
        print("⚠️  Confidence below threshold (0.5). Falling back to general_advice.")
        print("    Possible causes:")
        print("    - Query doesn't match any example queries well")
        print("    - Need to add more example queries to taxonomy.py")
    elif result.intent.code == "general_advice":
        print("⚠️  Matched general_advice intent.")
        print("    This is the fallback intent for unmatched queries.")
    else:
        print(f"✅ Successfully classified as '{result.intent.code}'")


async def interactive_mode():
    """Interactive mode for testing multiple queries."""
    print("Interactive Intent Diagnosis Mode")
    print("Type 'quit' to exit\n")
    
    while True:
        query = input("Enter query: ").strip()
        if query.lower() in ('quit', 'exit', 'q'):
            break
        if not query:
            continue
        await diagnose(query)
        print()


async def main():
    if len(sys.argv) > 1:
        query = " ".join(sys.argv[1:])
        await diagnose(query)
    else:
        await interactive_mode()


if __name__ == "__main__":
    asyncio.run(main())
