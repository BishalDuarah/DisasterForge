from abc import ABC, abstractmethod
from typing import Any, Dict, Generic, TypeVar
from pydantic import BaseModel

# Type variables for strict contract typing of agent inputs and outputs
InputType = TypeVar("InputType", bound=BaseModel)
OutputType = TypeVar("OutputType", bound=BaseModel)

class AgentIdentity(BaseModel):
    name: str
    role: str
    description: str

class BaseAgent(ABC, Generic[InputType, OutputType]):
    """
    Abstract base class defining the contract for all specialized agents
    within the DisasterForge AI Orchestration layer.
    """
    def __init__(self, identity: AgentIdentity):
        self.identity = identity

    @abstractmethod
    async def execute(
        self,
        input_data: InputType,
        context: Dict[str, Any] = None
    ) -> OutputType:
        """
        Executes the agent logic, coordinating with LLM providers
        to produce the structured OutputType.
        """
        pass

    @abstractmethod
    async def validate_output(
        self,
        output: OutputType,
        context: Dict[str, Any] = None
    ) -> bool:
        """
        Performs self-validation checks on the output to verify completeness,
        syntactic correctness, and requirement mapping.
        """
        pass
