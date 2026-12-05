# Changelog

## v0.2.1 (5 Dec 2026): first real-model evaluation
- **Results (gemini-3.5-flash-lite):** 28/30 strict and 29/30 relaxed execution accuracy; 10/10 seeded-error recoveries; 2.25 LLM calls and about 8 s per question. Reports in `data/AGENT_EVAL_REPORT.md` and `data/eval_runs/`.
- **Free tier (lessons from DocIntel):** `LLM_RPM` pacing; daily-quota 429s skip retries, move to the fallback model, then stop the eval cleanly; on-disk reply cache (`data/llm_cache/`) so runs resume; `thinking_level` dropped automatically for models that reject it; request timeout.
- **Parser:** accepts actions without the `arguments` wrapper (the model's most common error in the first run).
- **Prompts:** timings removed from observations, so prompts repeat exactly and cached replies are reused.
- **Grader:** respects the ground truth's rounding; relaxed top-1 matching uses any value of the answer row. Pre-fix report kept for transparency.
- **Eval report:** latency counts only live (uncached) questions.
- **Tests:** 102 → 110.

## v0.2.0 (18 Oct 2026): complete the original plan
- **LLM:** moved off the retired `gemini-2.0-flash` to `gemini-3.6-flash` with a `gemini-3.5-flash-lite` fallback; retries with exponential backoff on 429/5xx; immediate fallback on 404; real token counts from `usage_metadata`; `\nObservation:` stop sequence; `scripts/check_gemini.py`.
- **Agent:** MAX_RETRIES (2) is now enforced (`stop_reason=retry_budget`); parser prefers a real Action over a hallucinated Observation/Final Answer and uses `raw_decode` for JSON; LLM failures end the run cleanly; history rendered as real JSON; per-run `max_steps`; captures `final_sql`, `final_result`, tokens and `self_corrected`.
- **Guardrail:** column existence check with sqlglot `qualify()` (helpful "valid columns" hint for self-correction); optional PII denylist (`BLOCKED_COLUMNS`); blocks risky functions (`load_extension`, `pragma_*`), table-valued functions and schema-qualified tables; non-literal LIMITs replaced. Found by adding 10 red-team attacks (now 20, all blocked).
- **Database:** statement timeout via SQLite progress handler.
- **MCP:** real stdio client (`StdioMCPClient`, official SDK) and `MCP_TRANSPORT=stdio`; `get_table_sample` routed through the guardrail; `violation_type` in errors.
- **Evaluation:** new `agent_eval.py` (real LLM, execution accuracy strict/relaxed, seeded-error recovery, latency, tokens); `evaluator.py` relabelled as offline checks; benchmark v2.0 (60 cases; recovery cases now have questions).
- **Telemetry:** real tokens, configurable paid-equivalent prices (0 on free tier), stop reason, model; traces reload on start; tests no longer write to `data/traces` (old mock traces archived).
- **API/UI:** API honours `max_steps` (1 to 10), reports model and tokens, CORS limited to the UI; UI shows mock warning, model, tokens, stop reason, last SQL and the eval report.
- **Tests:** 54 → 102.
