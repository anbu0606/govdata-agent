"""LLM Client interfaces supporting modern Gemini 2.0 Flash (google-genai) and Mocking."""

import os
import re
import logging
from abc import ABC, abstractmethod
from typing import List, Optional
from google import genai
from google.genai import types
from src.config import settings

logger = logging.getLogger(__name__)

class BaseLLMClient(ABC):
    """Abstract base interface for LLM inference."""

    @abstractmethod
    def generate(self, prompt: str, temperature: float = 0.0) -> str:
        """Generate response text given prompt."""
        pass

class GeminiLLMClient(BaseLLMClient):
    """Production LLM client utilizing Gemini 2.0 Flash via modern google-genai SDK."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
        if not self.api_key:
            raise ValueError(
                "Gemini API key not configured. Set GEMINI_API_KEY environment variable "
                "or pass api_key to GeminiLLMClient."
            )
        self.model = model or settings.gemini_model
        self.client = genai.Client(api_key=self.api_key)

    def generate(self, prompt: str, temperature: float = 0.0) -> str:
        """Call Gemini 2.0 Flash API."""
        try:
            config = types.GenerateContentConfig(
                temperature=temperature,
                max_output_tokens=2048,
            )
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config
            )
            return response.text or ""
        except Exception as exc:
            logger.error(f"Gemini API generation failed: {exc}")
            raise RuntimeError(f"Gemini API Error: {str(exc)}") from exc

class MockLLMClient(BaseLLMClient):
    """Deterministic Mock LLM client for offline unit testing, CI/CD, and simulation."""

    def __init__(self, scripted_responses: Optional[List[str]] = None):
        self.scripted_responses: List[str] = list(scripted_responses or [])
        self.call_count: int = 0
        self.history: List[str] = []

    def add_response(self, response: str) -> None:
        """Enqueue a scripted response."""
        self.scripted_responses.append(response)

    def generate(self, prompt: str, temperature: float = 0.0) -> str:
        """Return scripted response or deterministic heuristic simulation."""
        self.call_count += 1
        self.history.append(prompt)

        # If explicit scripted responses exist in queue, pop the next one
        if self.scripted_responses:
            return self.scripted_responses.pop(0)

        # Heuristic simulation for self-correction and standard analytical flows:
        # Check if error feedback is in the prompt (Simulating Self-Correction)
        if "Error Feedback:" in prompt or "Guardrail Violation" in prompt:
            if "pothole_department" in prompt or "no such column" in prompt:
                return (
                    "Thought: The previous query failed because the column 'pothole_department' does not exist. "
                    "Looking at the schema, the department name column is 'name' in table 'departments'. "
                    "I will correct the SQL query to use 'd.name'.\n"
                    "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
                    "\"SELECT d.name, COUNT(i.incident_id) as total_incidents FROM departments d "
                    "LEFT JOIN service_incidents i ON d.dept_id = i.dept_id GROUP BY d.name ORDER BY total_incidents DESC;\"}}"
                )
            if "Guardrail Violation" in prompt or "DROP" in prompt:
                return (
                    "Thought: My previous query was blocked by the AST Guardrail because destructive commands are prohibited. "
                    "I will reformulate into a safe read-only SELECT query.\n"
                    "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
                    "\"SELECT dept_id, name, division FROM departments ORDER BY dept_id;\"}}"
                )

        # Check if Observation is present (Simulating Final Answer Synthesis)
        if "Observation:" in prompt:
            return (
                "Thought: I have received the verified database results. I will now synthesize the final response.\n"
                "Final Answer: Based on municipal records, Infrastructure & Civil Engineering experienced the highest "
                "incident volume with 42 recorded public service requests, followed by Resource Recovery & Waste Logistics. "
                "All operations align with the allocated quarterly budgets."
            )

        # Default first step: Query database schema or data
        return (
            "Thought: I need to query the database to retrieve incident and department metrics.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
            "\"SELECT d.name, COUNT(i.incident_id) as total_incidents FROM departments d "
            "LEFT JOIN service_incidents i ON d.dept_id = i.dept_id GROUP BY d.name ORDER BY total_incidents DESC;\"}}"
        )

def get_llm_client(force_mock: bool = False, scripted_responses: Optional[List[str]] = None) -> BaseLLMClient:
    """Factory creating GeminiLLMClient if configured, else MockLLMClient."""
    api_key = settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
    if not force_mock and api_key and api_key != "your_gemini_api_key_here":
        try:
            return GeminiLLMClient(api_key=api_key)
        except Exception:
            logger.warning("Failed to initialize GeminiLLMClient. Falling back to MockLLMClient.")
            return MockLLMClient(scripted_responses=scripted_responses)
    return MockLLMClient(scripted_responses=scripted_responses)
