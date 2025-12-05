import asyncio
import sys
from pathlib import Path

# Add project root to Python path
project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv

# Load environment variables
load_dotenv(dotenv_path=project_root / "config/.env.local")

from vestry.config import settings
from vestry.infrastructure.clients.llm import AsyncLLMClient


async def test_gemini():
    print("=" * 50)
    print("Testing Gemini API...")
    print("=" * 50)

    # Check if API key is loaded
    api_key = settings.google_api_key
    model = settings.gemini_model

    if not api_key:
        print("❌ ERROR: GOOGLE_API_KEY not found in environment variables")
        return

    print(f"✓ API Key present: {api_key[:10]}...")
    print(f"✓ Model: {model}")

    client = AsyncLLMClient()

    # Test 1: Simple request (no JSON mode)
    messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Say 'Hello, World!' and nothing else."},
    ]

    try:
        print("\n⏳ Test 1: Simple request (json_mode=False)...")
        response = await client.chat(messages, json_mode=False)
        print(f"✅ Response: {response}")
    except Exception as e:
        print(f"❌ Error: {type(e).__name__}: {e}")

    # Test 2: JSON mode request (this is what Strategist uses)
    json_messages = [
        {
            "role": "system",
            "content": "You are a helpful assistant that responds in JSON format.",
        },
        {
            "role": "user",
            "content": 'Return a JSON object with a single key "greeting" and value "Hello".',
        },
    ]

    try:
        print("\n⏳ Test 2: JSON mode request (json_mode=True)...")
        response = await client.chat(json_messages, json_mode=True)
        print(f"✅ Response: {response}")

        # Validate it's actually JSON
        import json

        parsed = json.loads(response)
        print(f"✅ Valid JSON: {parsed}")
    except Exception as e:
        print(f"❌ Error: {type(e).__name__}: {e}")

        # Provide helpful guidance
        if "400" in str(e):
            print("\n💡 Hint: 400 Bad Request - check error details above")
            print(f"   Current model: {settings.gemini_model}")
        elif "401" in str(e) or "403" in str(e):
            print("\n💡 Hint: Authentication error. Check your GOOGLE_API_KEY.")
        elif "429" in str(e):
            print("\n💡 Hint: Rate limit exceeded. Wait a moment and try again.")

    print("\n" + "=" * 50)
    print("Tests complete!")
    await client.close()


if __name__ == "__main__":
    asyncio.run(test_gemini())
