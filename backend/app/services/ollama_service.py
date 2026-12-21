
import requests

OLLAMA_URL = "http://localhost:11434"

GENERATION_MODEL = "llama3.2:3b"
EMBEDDING_MODEL = "nomic-embed-text"


def generate_response(prompt):
    url = f"{OLLAMA_URL}/api/generate"

    payload = {
        "model": GENERATION_MODEL,
        "prompt": prompt,
        "stream": False
    }

    response = requests.post(
        url,
        json=payload,
        timeout=180
    )

    response.raise_for_status()

    return response.json()["response"]


def generate_embedding(text):
    url = f"{OLLAMA_URL}/api/embed"

    payload = {
        "model": EMBEDDING_MODEL,
        "input": text
    }

    response = requests.post(
        url,
        json=payload,
        timeout=120
    )

    response.raise_for_status()

    return response.json()["embeddings"][0]
