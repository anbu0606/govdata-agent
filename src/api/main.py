"""FastAPI REST API for GovData-Agent."""

from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.config import settings
from src.agent.orchestrator import GovDataAgentOrchestrator
from src.database.connection import db_manager
from src.database.schema_catalog import catalog
from src.telemetry.tracer import tracer
from src.telemetry.evaluator import BenchmarkEvaluator, EvaluationReport

app = FastAPI(
    title="GovData-Agent API",
    description="Autonomous Municipal Data Agent with Model Context Protocol (MCP) & AST Guardrails",
    version="0.1.0"
)

# Enable CORS for local Streamlit UI or web clients
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Instantiate global orchestrator
orchestrator = GovDataAgentOrchestrator()

# Request & Response Models
class QueryRequest(BaseModel):
    query: str = Field(description="Natural language analytical question", min_length=2)
    max_steps: Optional[int] = Field(default=None, description="Optional step budget override (1 to 10)")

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
    total_duration_ms: float
    queries_executed: List[str]
    retries_used: int
    loop_detected: bool
    steps: List[StepResponse]

@app.get("/v1/health")
def get_health() -> Dict[str, Any]:
    """Health check verifying database connectivity and records count."""
    try:
        tables = catalog.get_table_names()
        telemetry = db_manager.execute_read_only_query("SELECT COUNT(*) as count FROM service_incidents;")
        incidents_count = telemetry["rows"][0]["count"] if telemetry["rows"] else 0
        return {
            "status": "healthy",
            "database": "sqlite_readonly",
            "active_tables": tables,
            "incidents_count": incidents_count,
            "mcp_server": settings.mcp_server_name
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database health check failed: {str(exc)}")

@app.post("/v1/agent/query", response_model=QueryResponse)
async def execute_agent_query(request: QueryRequest) -> QueryResponse:
    """Execute an analytical request through the autonomous ReAct agent."""
    try:
        max_steps = request.max_steps or settings.max_steps
        trajectory = await orchestrator.run(user_query=request.query)

        steps_data = [
            StepResponse(
                step_number=s.step_number,
                thought=s.thought,
                tool_name=s.action.tool_name if s.action else None,
                tool_args=s.action.tool_args if s.action else {},
                observation=s.observation,
                is_error=s.is_error,
                error_message=s.error_message,
                duration_ms=s.duration_ms
            )
            for s in trajectory.steps
        ]

        return QueryResponse(
            session_id=trajectory.session_id,
            query=trajectory.user_query,
            final_answer=trajectory.final_answer,
            success=trajectory.success,
            total_duration_ms=trajectory.total_duration_ms,
            queries_executed=trajectory.queries_executed,
            retries_used=trajectory.retries_used,
            loop_detected=trajectory.loop_detected,
            steps=steps_data
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {str(exc)}")

@app.get("/v1/schema")
def get_database_schema() -> Dict[str, Any]:
    """Retrieve full database catalog schema and table specifications."""
    return catalog.get_full_schema()

@app.get("/v1/telemetry")
def get_telemetry():
    """Retrieve aggregate telemetry and operational health KPIs."""
    return tracer.get_summary().model_dump()

@app.get("/v1/benchmark")
def get_benchmark_report() -> Dict[str, Any]:
    """Execute the 50-query golden benchmark and return verified report."""
    evaluator = BenchmarkEvaluator()
    report = evaluator.run_evaluation()
    return report.model_dump()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api.main:app", host="127.0.0.1", port=8000, reload=True)
