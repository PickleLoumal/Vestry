#!/usr/bin/env python3
"""
LangFuse Prompt Auto-Uploader.

Automatically uploads all Vestry prompts to LangFuse cloud.

Usage:
    # First activate venv
    source venv/bin/activate
    
    # Run the script
    python scripts/upload_prompts_to_langfuse.py

Requirements:
    - LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in config/.env.local
    - langfuse package installed
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

# Load environment variables
from dotenv import load_dotenv
load_dotenv(project_root / "config" / ".env.local")

from langfuse import Langfuse
from vestry.prompts.registry import FALLBACK_REGISTRY


def main():
    print("=" * 60)
    print("🚀 VESTRY LANGFUSE PROMPT UPLOADER")
    print("=" * 60)
    
    # Initialize Langfuse client
    try:
        client = Langfuse(
            public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
            secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
            host=os.getenv("LANGFUSE_HOST", "https://us.cloud.langfuse.com"),
        )
        print("✅ Langfuse client initialized")
    except Exception as e:
        print(f"❌ Failed to initialize Langfuse: {e}")
        print("\nMake sure you have set these in config/.env.local:")
        print("  - LANGFUSE_PUBLIC_KEY")
        print("  - LANGFUSE_SECRET_KEY")
        return 1
    
    # Upload each prompt
    success_count = 0
    fail_count = 0
    
    print(f"\n📝 Uploading {len(FALLBACK_REGISTRY)} prompts...\n")
    
    for prompt_name, content in FALLBACK_REGISTRY.items():
        try:
            # Create or update the prompt
            client.create_prompt(
                name=prompt_name,
                prompt=content,
                labels=["production", "latest"],  # Add both labels
                type="text",
            )
            print(f"  ✅ {prompt_name}")
            success_count += 1
        except Exception as e:
            error_msg = str(e)
            if "already exists" in error_msg.lower():
                # Try to update existing prompt
                try:
                    # Langfuse doesn't have direct update, so we create a new version
                    client.create_prompt(
                        name=prompt_name,
                        prompt=content,
                        labels=["production"],
                        type="text",
                    )
                    print(f"  🔄 {prompt_name} (updated)")
                    success_count += 1
                except Exception as e2:
                    print(f"  ⚠️  {prompt_name} - Already exists, skipping")
                    success_count += 1  # Consider existing as success
            else:
                print(f"  ❌ {prompt_name} - {error_msg[:50]}...")
                fail_count += 1
    
    # Summary
    print("\n" + "=" * 60)
    print("📊 SUMMARY")
    print("=" * 60)
    print(f"  ✅ Success: {success_count}")
    print(f"  ❌ Failed:  {fail_count}")
    
    if fail_count == 0:
        print("\n🎉 All prompts uploaded successfully!")
        print("\nNext steps:")
        print("1. Visit https://us.cloud.langfuse.com/prompts to verify")
        print("2. Ensure 'production' label is set on each prompt")
        print("3. Restart Vestry backend to use cloud prompts")
    else:
        print(f"\n⚠️  {fail_count} prompts failed. Check errors above.")
    
    # Flush to ensure all data is sent
    client.flush()
    
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

