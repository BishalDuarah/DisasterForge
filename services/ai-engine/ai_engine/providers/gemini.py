import httpx
import json
import time
from typing import Dict, Any
from ai_engine.providers.base import (
    LLMProvider,
    LLMProviderError,
    LLMTimeoutError,
    LLMRateLimitError,
    LLMInvalidResponseError
)

def adapt_to_gemini_schema(schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Adapts a standard Pydantic JSON Schema into a Gemini-compatible JSON schema:
    1. Inlines all nested $ref definitions from $defs.
    2. Converts type names to uppercase (e.g. 'object' -> 'OBJECT').
    3. Retains only Gemini-supported validation fields (type, description, enum, properties, required, items).
    """
    defs = schema.get("$defs", {})

    def resolve_refs(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                ref_path = node["$ref"]
                ref_name = ref_path.split("/")[-1]
                if ref_name in defs:
                    resolved = resolve_refs(defs[ref_name])
                    merged = {k: v for k, v in node.items() if k != "$ref"}
                    merged.update(resolved)
                    return merged
            return {k: resolve_refs(v) for k, v in node.items() if k != "$defs"}
        elif isinstance(node, list):
            return [resolve_refs(item) for item in node]
        return node

    inlined = resolve_refs(schema)

    def clean_schema(node: Any) -> Any:
        if not isinstance(node, dict):
            return node

        cleaned: Dict[str, Any] = {}
        type_mapping = {
            "string": "STRING",
            "number": "NUMBER",
            "integer": "INTEGER",
            "boolean": "BOOLEAN",
            "array": "ARRAY",
            "object": "OBJECT"
        }

        t = node.get("type")
        if t in type_mapping:
            cleaned["type"] = type_mapping[t]
        elif t:
            cleaned["type"] = str(t).upper()

        if "description" in node:
            cleaned["description"] = node["description"]

        if "enum" in node:
            cleaned["enum"] = [str(x) for x in node["enum"]]

        # Handle Object properties
        if node.get("type") == "object" or "properties" in node:
            cleaned["type"] = "OBJECT"
            if "properties" in node:
                cleaned["properties"] = {
                    k: clean_schema(v) for k, v in node["properties"].items()
                }
            if "required" in node:
                cleaned["required"] = node["required"]

        # Handle Array items
        if node.get("type") == "array" or "items" in node:
            cleaned["type"] = "ARRAY"
            if "items" in node:
                cleaned["items"] = clean_schema(node["items"])

        return cleaned

    return clean_schema(inlined)


class GeminiProvider(LLMProvider):
    """
    Concrete LLMProvider that communicates with Google's Gemini REST API.
    Sends API keys via headers to prevent leakages in URLs.
    """
    def __init__(self, api_key: str, model: str, timeout_seconds: float = 60.0):
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def generate_structured(
        self,
        system_instruction: str,
        user_prompt: str,
        response_schema: Dict[str, Any]
    ) -> Dict[str, Any]:

        if not self.api_key or self.api_key.strip() == "":
            raise LLMProviderError("Gemini API key is not configured.")

        # Adapt Pydantic schema to Gemini subset
        gemini_schema = adapt_to_gemini_schema(response_schema)

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key
        }

        payload = {
            "systemInstruction": {
                "parts": [{"text": system_instruction}]
            },
            "contents": [
                {"parts": [{"text": user_prompt}]}
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": gemini_schema
            }
        }

        start_time = time.time()
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=self.timeout_seconds
                )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"Gemini API request timed out after {self.timeout_seconds} seconds.") from exc
        except Exception as exc:
            raise LLMProviderError(f"Network request to Gemini failed: {exc}") from exc

        latency_ms = int((time.time() - start_time) * 1000)

        if response.status_code == 429:
            raise LLMRateLimitError("Gemini rate limit exceeded. Please retry later.")
        elif response.status_code in (401, 403):
            raise LLMProviderError("Authentication failed with Gemini API key.")
        elif response.status_code != 200:
            raise LLMProviderError(f"Gemini API returned error code {response.status_code}: {response.text}")

        try:
            resp_data = response.json()
        except ValueError as exc:
            raise LLMInvalidResponseError("Gemini returned invalid JSON.") from exc

        # Extract candidates
        candidates = resp_data.get("candidates", [])
        if not candidates:
            raise LLMInvalidResponseError("No candidates returned from Gemini.")

        text_content = candidates[0].get("content", {}).get("parts", [{}])[0].get("text")
        if not text_content:
            raise LLMInvalidResponseError("Empty response candidate text.")

        try:
            parsed_output = json.loads(text_content)
        except ValueError as exc:
            raise LLMInvalidResponseError("Gemini response candidate text is not valid JSON.") from exc

        # Extract usage metadata if available
        usage = resp_data.get("usageMetadata", {})
        metadata = {
            "model_provider": "gemini",
            "model_name": self.model,
            "latency_ms": latency_ms,
            "input_tokens": usage.get("promptTokenCount"),
            "output_tokens": usage.get("candidatesTokenCount"),
            "total_tokens": usage.get("totalTokenCount")
        }

        # Embed metadata with a private key
        parsed_output["_metadata"] = metadata
        return parsed_output
