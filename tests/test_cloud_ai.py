
from ai_engine.cloud_ai import ask_cloud_ai


print("Testing ALFRED Cloud AI...")

response = ask_cloud_ai(
    "Introduce yourself as ALFRED, a professional personal AI assistant."
)

print("\nALFRED CLOUD AI:")
print(response)
