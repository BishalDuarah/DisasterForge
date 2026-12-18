from abc import ABC, abstractmethod
from typing import Dict, Any

# Custom normalized LLM provider exceptions
class LLMProviderError(Exception):
    """Base exception for all LLM provider failures."""
    pass

class LLMTimeoutError(LLMProviderError):
    """Raised when the LLM provider call times out."""
    pass

class LLMRateLimitError(LLMProviderError):
    """Raised when request limits are exceeded (HTTP 429)."""
    pass

class LLMInvalidResponseError(LLMProviderError):
    """Raised when the output is empty or structurally malformed."""
    pass

class LLMProvider(ABC):
    """
    Abstract interface for LLM integrations supporting schema-constrained structured output.
    """
    @abstractmethod
    async def generate_structured(
        self,
        system_instruction: str,
        user_prompt: str,
        response_schema: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Submits prompts and a target JSON response schema, returning a normalized JSON dictionary.
        Raises normalized LLMProviderError exceptions on failure.
        """
        pass
