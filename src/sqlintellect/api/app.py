"""The FastAPI application.

Design rules:
  * ONE execution path. Questions and edited SQL both end in `QueryService`, which owns the
    guardrails. This file contains no SQL logic and never opens a database connection to
    the ITSM data itself.
  * Domain outcomes are not HTTP errors. A blocked query or a clarification request is a
    normal answer (HTTP 200, `status` says which), because the client must show it to the user.
    HTTP errors are for malformed requests (422), auth (401), abuse limits (429/503) and
    an unavailable model (502).
  * The app is built by `create_app(service=...)` so tests can inject a scripted model.
"""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response

from sqlintellect.api.history import FeedbackItem, HistoryItem, HistoryStore
from sqlintellect.api.limits import BusyGate, RateLimiter
from sqlintellect.api.schemas import (ErrorResponse, FeedbackRequest, FeedbackResponse, QueryRequest,
                                      QueryResponse, SchemaResponse, TableOut, jsonable_rows)
from sqlintellect.config import Settings, get_settings
from sqlintellect.pipeline import QueryService

log = logging.getLogger(__name__)

DESCRIPTION = """
Ask questions about the IT service-management database in English.

Every answer carries a **status** (`ok`, `blocked`, `clarification`, `cannot_answer`, `error`),
the SQL that was proposed and the SQL that actually ran, the guardrail verdicts, and a
**confidence report** showing which hallucination checks passed. Confidence is an estimate,
not a guarantee.
"""


def _build_service(settings: Settings) -> QueryService:
    from sqlintellect.db import readonly_engine
    from sqlintellect.llm import make_client
    vm = settings.verify_llm_model or None
    return QueryService(make_client(settings), readonly_engine(settings),
                        verify_llm=make_client(settings, model=vm) if vm else None)


def create_app(service: QueryService | None = None, store: HistoryStore | None = None,
               settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    limiter = RateLimiter(cfg.api_rate_limit_per_minute)
    gate = BusyGate(cfg.api_max_concurrent_queries)
    api_key = cfg.api_key.get_secret_value() if cfg.api_key else ""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service or _build_service(cfg)
        app.state.store = store or HistoryStore(cfg.history_db_path)
        app.state.gate = gate  # exposed so tests can occupy the slot
        yield

    app = FastAPI(title="SQLIntellect API", version="0.4.0", description=DESCRIPTION, lifespan=lifespan)

    def svc(request: Request) -> QueryService:
        return request.app.state.service

    def hist(request: Request) -> HistoryStore:
        return request.app.state.store

    def require_key(x_api_key: str | None = Header(default=None, description="Required only if the server sets API_KEY.")):
        # compare_digest: constant-time comparison, so response timing leaks nothing about the key.
        if api_key and not (x_api_key and secrets.compare_digest(x_api_key, api_key)):
            raise HTTPException(401, "missing or invalid X-API-Key")

    auth = [Depends(require_key)]

    @app.get("/health", tags=["meta"], summary="Liveness check (no auth)")
    def health() -> dict:
        return {"status": "ok"}

    # ------------------------------------------------------------------ query

    @app.post("/v1/query", response_model=QueryResponse, dependencies=auth, tags=["query"],
              responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 429: {"model": ErrorResponse},
                         502: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
              summary="Ask a question, or run edited SQL")
    def query(body: QueryRequest, request: Request, response: Response,
              service: QueryService = Depends(svc), store: HistoryStore = Depends(hist)) -> QueryResponse:
        client = request.client.host if request.client else "unknown"
        wait = limiter.check(client)
        if wait is not None:
            raise HTTPException(429, f"rate limit exceeded; retry in {wait:.0f}s", headers={"Retry-After": str(int(wait))})

        parent = None
        if body.parent_id is not None:
            parent = store.get(body.parent_id)
            if parent is None:
                raise HTTPException(404, f"history item {body.parent_id} not found")

        if not gate.try_enter():
            raise HTTPException(503, "the server is busy; try again shortly", headers={"Retry-After": "5"})
        try:
            if body.question is not None:
                result = service.ask(body.question, verify=body.verify)
                if result.status == "error" and not result.sql:
                    # The model never produced an answer (outage, invalid output): a gateway problem, not a verdict.
                    log.error("generation failed", extra={"error": result.error})
                    raise HTTPException(502, "the language model could not produce an answer; try again")
            else:
                # User-edited SQL: the SAME guardrails. This is the whole point of the single path.
                result = service.run_sql(body.sql, source="user")
                if parent is not None:
                    result = result.model_copy(update={"question": parent.question})
        finally:
            gate.leave()

        qid = store.record(result, parent_id=body.parent_id)
        response.headers["Location"] = f"/v1/history/{qid}"
        return QueryResponse(id=qid, **jsonable_rows(result).model_dump())

    # ------------------------------------------------------------------ schema

    @app.get("/v1/schema", response_model=SchemaResponse, dependencies=auth, tags=["schema"],
             summary="Tables and columns the system can query")
    def schema(service: QueryService = Depends(svc)) -> SchemaResponse:
        # Only what a user needs to ask good questions. Sample values are deliberately NOT exposed.
        s = service.prompt_engine.schema
        allowed = service.cfg.allowed_tables or set(s.tables)
        tables = [TableOut(name=t.name, description=t.description,
                           columns=[{"name": c.name, "type": c.type, "nullable": c.nullable,
                                     "primary_key": c.primary_key, "description": c.description} for c in t.columns],
                           foreign_keys=[fk.model_dump() for fk in t.foreign_keys])
                  for t in s.tables.values() if t.name in allowed]
        return SchemaResponse(data_start=s.data_start, data_as_of=s.data_as_of, tables=tables)

    # ------------------------------------------------------------------ history and feedback

    @app.get("/v1/history", response_model=list[HistoryItem], dependencies=auth, tags=["history"],
             summary="Recent questions, newest first (no result rows are stored)")
    def history(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                store: HistoryStore = Depends(hist)) -> list[HistoryItem]:
        return store.list(limit, offset)

    @app.get("/v1/history/{query_id}", response_model=HistoryItem, dependencies=auth, tags=["history"],
             responses={404: {"model": ErrorResponse}})
    def history_item(query_id: int, store: HistoryStore = Depends(hist)) -> HistoryItem:
        item = store.get(query_id)
        if item is None:
            raise HTTPException(404, f"history item {query_id} not found")
        return item

    @app.post("/v1/history/{query_id}/feedback", response_model=FeedbackResponse, status_code=201,
              dependencies=auth, tags=["feedback"],
              responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
              summary="Mark an answer correct or incorrect")
    def feedback(query_id: int, body: FeedbackRequest, service: QueryService = Depends(svc),
                 store: HistoryStore = Depends(hist)) -> FeedbackResponse:
        item = store.get(query_id)
        if item is None:
            raise HTTPException(404, f"history item {query_id} not found")
        if body.corrected_sql:
            # Feedback is untrusted and feeds future evals and prompts: a "correction" must at least be safe SQL.
            report = service.validator.validate(body.corrected_sql)
            if not report.allowed:
                why = "; ".join(v.reason for v in report.violations)
                raise HTTPException(422, f"corrected_sql is rejected by the guardrails: {why}")
        fid = store.add_feedback(query_id, body.verdict, body.corrected_sql, body.note)
        return FeedbackResponse(feedback_id=fid)

    return app


def app_factory() -> FastAPI:
    """Entry point for `uvicorn sqlintellect.api.app:app_factory --factory`."""
    logging.basicConfig(level=get_settings().log_level)
    return create_app()
