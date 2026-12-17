
from ai_engine.ai_router import ask_ai


print("=" * 45)
print("       ALFRED AI ROUTER TEST")
print("=" * 45)

# Test local AI
print("\nTesting NVIDIA Nemotron...")
local_response = ask_ai(
    "Introduce yourself in one sentence.",
    model="local"
)
print("NEMOTRON:", local_response)


# Test cloud AI
print("\nTesting Cloudflare GLM...")
cloud_response = ask_ai(
    "Introduce yourself in one sentence.",
    model="cloud"
)
print("GLM:", cloud_response)


print("\nAI router testing completed.")
