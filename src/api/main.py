"""FastAPI REST API for GovData-Agent. Swagger docs at /docs."""

from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import settings
from src.agent.orchestrator import GovDataAgentOrchestrator
from src.agent.llm_client import get_llm_client
from src.database.connection import db_manager
from src.database.schema_catalog import catalog
from src.telemetry.tracer import tracer
from src.telemetry.evaluator import BenchmarkEvaluator

app = FastAPI(
    title="GovData-Agent API",
    description="Natural-language analytics agent over a council database, using MCP tools and an AST SQL guardrail",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],  # the Streamlit UI
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# One LLM client shared by all requests (Gemini if a key is set, otherwise the mock)
llm_client = get_llm_client()


class QueryRequest(BaseModel):
    query: str = Field(description="Natural language analytical question", min_length=2, max_length=1000)
    max_steps: Optional[int] = Field(default=None, ge=1, le=10, description="Optional step budget (1 to 10)")


class StepResponse(BaseModel):
    step_number: int
    thought: str
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    observation: Optional[Any] = None
    is_error: bool = False
    error_message: Optional[str] = None
    duration_ms: float


class QueryResponse(BaseModel):
    session_id: str
    query: str
    final_answer: Optional[str]
    success: bool
    stop_reason: str
    model_name: str
    total_duration_ms: float
    queries_executed: List[str]
    final_sql: Optional[str]
    retries_used: int
    self_corrected: bool
    loop_detected: bool
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    steps: List[StepResponse]


@app.get("/v1/health")
def get_health() -> Dict[str, Any]:
    """Health check: database reachable, which LLM is active."""
    try:
        tables = catalog.get_table_names()
        res = db_manager.execute_read_only_query("SELECT COUNT(*) AS count FROM service_incidents;")
        return {
            "status": "healthy",
            "database": "sqlite_readonly",
            "active_tables": tables,
            "incidents_count": res["rows"][0]["count"] if res["rows"] else 0,
            "mcp_server": settings.mcp_server_name,
            "mcp_transport": settings.mcp_transport,
            "llm": {"model": llm_client.model_name, "is_mock": llm_client.is_mock},
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database health check failed: {str(exc)}")


@app.post("/v1/agent/query", response_model=QueryResponse)
async def execute_agent_query(request: QueryRequest) -> QueryResponse:
    """Run the ReAct agent on one question and return the full trajectory."""
    try:
        orchestrator = GovDataAgentOrchestrator(llm_client=llm_client, max_steps=request.max_steps)
        t = await orchestrator.run(user_query=request.query)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {str(exc)}")

    return QueryResponse(
        session_id=t.session_id,
        query=t.user_query,
        final_answer=t.final_answer,
        success=t.success,
        stop_reason=t.stop_reason,
        model_name=t.model_name,
        total_duration_ms=t.total_duration_ms,
        queries_executed=t.queries_executed,
        final_sql=t.final_sql,
        retries_used=t.retries_used,
        self_corrected=t.self_corrected,
        loop_detected=t.loop_detected,
        llm_calls=t.llm_calls,
        prompt_tokens=t.prompt_tokens,
        completion_tokens=t.completion_tokens,
        steps=[
            StepResponse(
                step_number=s.step_number,
                thought=s.thought,
                tool_name=s.action.tool_name if s.action else None,
                tool_args=s.action.tool_args if s.action else {},
                observation=s.observation,
                is_error=s.is_error,
                error_message=s.error_message,
                duration_ms=s.duration_ms,
            )
            for s in t.steps
        ],
    )


@app.get("/v1/schema")
def get_database_schema() -> Dict[str, Any]:
    """Full database catalog."""
    return catalog.get_full_schema()


@app.get("/v1/telemetry")
def get_telemetry() -> Dict[str, Any]:
    """Aggregate KPIs across recorded agent runs."""
    return tracer.get_summary().model_dump()


@app.get("/v1/benchmark")
def get_benchmark_report() -> Dict[str, Any]:
    """Offline checks: guardrail attack suite + ground-truth SQL validation (no LLM).

    For real agent accuracy run: python -m src.telemetry.agent_eval
    """
    return BenchmarkEvaluator().run_evaluation().model_dump()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api.main:app", host="127.0.0.1", port=8000, reload=True)
