import asyncio
import os
from dotenv import load_dotenv
from vestry.agents.scout.llm import AsyncLLMClient

# Load environment variables
load_dotenv(dotenv_path="config/.env.local")

async def test_llm_chain():
    print("Testing LLM Chain (Gemini -> Grok Fallback)...")
    
    client = AsyncLLMClient()
    print(f"Client initialized. Enabled: {client.enabled}")
    print(f"Gemini Key Present: {bool(client.google_api_key)}")
    print(f"Grok Key Present: {bool(client.grok_api_key)}")
    
    # Force Gemini to fail to test fallback if Grok is available
    if client.grok_api_key:
        print("\n--- Simulating Gemini Failure ---")
        original_key = client.google_api_key
        client.google_api_key = "INVALID_KEY" # This should trigger fallback
        
        messages = [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "Say 'Fallback Works' if you are Grok."}
        ]
        
        try:
            response = await client.chat(messages)
            print(f"Fallback Response: {response}")
        except Exception as e:
            print(f"Fallback Error: {e}")
        finally:
            client.google_api_key = original_key
            
    # Test Normal Operation (Gemini)
    print("\n--- Testing Primary (Gemini) ---")
    messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Say 'Primary Works' if you are Gemini."}
    ]
    try:
        response = await client.chat(messages)
        print(f"Primary Response: {response}")
    except Exception as e:
        print(f"Primary Error: {e}")

    await client.close()

if __name__ == "__main__":
    asyncio.run(test_llm_chain())

