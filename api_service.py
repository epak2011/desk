"""Standalone FastAPI bridge between Lovable and canonical Trading Desk state."""

from __future__ import annotations

import os
import uuid
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import api_repository
import unsubscribe
import strategy_research
import standalone_research
import etf_research
import strategy_coverage
import tqqq_timing
import fund_simulator
import pullback_research
import valuation_research
import annual_january
import research_refresh
import january_ledger
import january_comparison
import momentum_research
import academic_stock_research
import five_strategy_replication
import published_strategy_research
from api_auth import AuthenticationUnavailable, TokenVerificationError, VerifiedIdentity, verify_access_token
from operator_access import owner_access_allowed
from public_contract import error_payload


def _origins() -> list[str]:
    configured = [value.strip() for value in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",") if value.strip()]
    return configured or ["http://localhost:3000", "http://localhost:5173"]


app = FastAPI(
    title="Trading Desk Frontend API",
    version="2.0.0",
    docs_url="/docs" if os.environ.get("API_DOCS_ENABLED", "").lower() == "true" else None,
    redoc_url=None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "If-Match", "X-Request-ID"],
)


@app.exception_handler(HTTPException)
async def contract_http_exception_handler(request: Request, exc: HTTPException):
    if isinstance(exc.detail, dict) and "meta" in exc.detail and "error" in exc.detail:
        return JSONResponse(status_code=exc.status_code, content=exc.detail, headers=exc.headers)
    return await http_exception_handler(request, exc)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Trading-Desk-Revision"] = str(os.environ.get("RENDER_GIT_COMMIT") or "local")[:12]
    response.headers["X-Trading-Desk-Contract"] = str(api_repository.public_contract.PUBLIC_CONTRACT_VERSION)
    response.headers["X-Trading-Desk-Contract-Fingerprint"] = str(
        api_repository.public_contract.app_manifest_payload().get("contract_fingerprint") or ""
    )
    return response


def _http_error(request: Request, status: int, code: str, message: str, *, retryable: bool = False):
    raise HTTPException(
        status_code=status,
        detail=error_payload(code, message, retryable=retryable, request_id=request.state.request_id),
    )


def current_identity(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> VerifiedIdentity:
    scheme, _, token = str(authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        _http_error(request, 401, "unauthorized", "Sign in to access this workspace.")
    try:
        return verify_access_token(token.strip())
    except AuthenticationUnavailable:
        raise HTTPException(status_code=503, detail=error_payload(
            "service_unavailable", "Authentication is temporarily unavailable.",
            retryable=False, request_id=request.state.request_id), headers={"Retry-After": "60"})
    except TokenVerificationError as exc:
        _http_error(request, 401, "unauthorized", str(exc))


Identity = Annotated[VerifiedIdentity, Depends(current_identity)]


def current_owner(request: Request, identity: Identity) -> VerifiedIdentity:
    if not owner_access_allowed(
        {"user_id": identity.user_id, "email": identity.email},
        os.environ.get("TRADING_DESK_OWNER_EMAIL", ""),
    ):
        _http_error(request, 403, "forbidden", "This operator resource is available only to the Trading Desk owner.")
    return identity


OwnerIdentity = Annotated[VerifiedIdentity, Depends(current_owner)]


def _run(request: Request, operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except (api_repository.backend_layer.DatabaseUnavailable, api_repository.backend_layer.HistoryReadBudgetExceeded):
        raise HTTPException(status_code=503, detail=error_payload(
            "service_unavailable", "Trading Desk data is temporarily unavailable.",
            retryable=False, request_id=request.state.request_id), headers={"Retry-After": "60"})
    except ValueError as exc:
        _http_error(request, 422, "invalid_ticker", str(exc))
    except api_repository.NotFoundError as exc:
        _http_error(request, 404, "not_found", str(exc))
    except api_repository.ConflictError as exc:
        _http_error(request, 409, "workspace_conflict", str(exc), retryable=True)
    except HTTPException:
        raise
    except Exception:
        _http_error(request, 503, "service_unavailable", "Trading Desk data is temporarily unavailable.", retryable=True)


@app.get("/v1/health")
def health():
    return api_repository.health()


@app.get("/v1/app-manifest")
def app_manifest():
    return api_repository.app_manifest()


@app.post("/v1/notifications/unsubscribe")
def unsubscribe_email(request: Request, payload: dict[str, Any]):
    """A signed link authorizes opt-out only; no account data is returned."""
    secret = os.environ.get("UNSUBSCRIBE_SECRET", "").strip()
    if not secret:
        _http_error(request, 503, "email_unavailable", "Email preferences are temporarily unavailable.")
    token = str(payload.get("token") or "")
    if len(token) > 2048:
        _http_error(request, 422, "invalid_link", "This email preference link is invalid or expired.")
    try:
        verified = unsubscribe.verify_token(token, secret)
    except ValueError:
        _http_error(request, 422, "invalid_link", "This email preference link is invalid or expired.")
    _run(request, api_repository.backend_layer.unsubscribe_notifications, verified["user_id"], verified["email"])
    # Same response for an already-disabled/missing subscription.
    return {"status": "unsubscribed"}


@app.get("/v1/regime")
def regime(request: Request):
    return _run(request, api_repository.regime)


@app.post("/v1/regime/requests", status_code=202)
def request_regime(request: Request, identity: Identity):
    return _run(request, api_repository.request_regime, identity.user_id)


@app.get("/v1/regime-requests/{job_id}")
def regime_request(job_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.regime_request, job_id, identity.user_id)


@app.get("/v1/decisions/{ticker}")
def decision(ticker: str, request: Request):
    return _run(request, api_repository.decision, ticker)


@app.get("/v1/positions/{ticker}/assessment")
def position_assessment(ticker: str, request: Request, identity: Identity):
    return _run(request, api_repository.position_assessment, ticker, identity.user_id)


@app.post("/v1/decisions/{ticker}/requests", status_code=202)
def request_decision(ticker: str, request: Request, identity: Identity, response: Response):
    result = _run(request, api_repository.request_decision, ticker, identity.user_id)
    if result.get("status") == "ready":
        response.status_code = 200
    return result


@app.post("/v1/decisions/{ticker}/research/requests", status_code=202)
def request_research(ticker: str, request: Request, identity: Identity, response: Response):
    result = _run(request, api_repository.request_research, ticker, identity.user_id)
    if result.get("status") == "ready":
        response.status_code = 200
    return result


@app.get("/v1/analysis-requests/{job_id}")
def analysis_request(job_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.analysis_request, job_id, identity.user_id)


@app.get("/v1/workspace")
def workspace(request: Request, identity: Identity):
    return _run(request, api_repository.workspace, identity.user_id)


@app.patch("/v1/workspace")
def patch_workspace(payload: dict[str, Any], request: Request, identity: Identity):
    return _run(request, api_repository.patch_workspace, identity.user_id, payload)


@app.get("/v1/watchlist")
def watchlist(
    request: Request,
    identity: Identity,
    sort_by: str | None = None,
    direction: str = "default",
):
    return _run(
        request,
        api_repository.watchlist,
        identity.user_id,
        sort_by=sort_by,
        direction=direction,
    )


@app.put("/v1/watchlist/{ticker}")
def add_watchlist_ticker(ticker: str, request: Request, identity: Identity):
    return _run(request, api_repository.set_watchlist_ticker, identity.user_id, ticker, present=True)


@app.delete("/v1/watchlist/{ticker}", status_code=204)
def remove_watchlist_ticker(ticker: str, request: Request, identity: Identity):
    _run(request, api_repository.set_watchlist_ticker, identity.user_id, ticker, present=False)
    return Response(status_code=204)


@app.get("/v1/attention")
def attention(request: Request, identity: Identity):
    return _run(request, api_repository.attention, identity.user_id)


@app.get("/v1/portfolio")
def portfolio(request: Request, identity: Identity):
    return _run(request, api_repository.portfolio, identity.user_id)


@app.get("/v1/ideas")
def ideas(request: Request, identity: Identity):
    return _run(request, api_repository.ideas, identity.user_id)


@app.post("/v1/ideas/requests", status_code=202)
def request_ideas(payload: dict[str, Any], request: Request, identity: Identity):
    return _run(request, api_repository.request_ideas, identity.user_id, payload)


@app.post("/v1/ideas/{run_id}/rerun", status_code=202)
def rerun_ideas(run_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.rerun_ideas, identity.user_id, run_id)


@app.post("/v1/ideas/{run_id}/metrics/requests", status_code=202)
def refresh_idea_metrics(run_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.refresh_idea_metrics, identity.user_id, run_id)


@app.delete("/v1/ideas/{run_id}")
def delete_idea_run(run_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.delete_idea_run, identity.user_id, run_id)


@app.get("/v1/idea-requests/{job_id}")
def idea_request(job_id: str, request: Request, identity: Identity):
    return _run(request, api_repository.idea_request, job_id, identity.user_id)


@app.get("/v1/system-health")
def system_health(request: Request, identity: Identity):
    return _run(request, api_repository.system_health, identity.user_id)


@app.get("/v1/methodology")
def methodology(request: Request):
    return _run(request, api_repository.methodology)


@app.get("/v1/calibration")
def calibration(request: Request, identity: Identity):
    include_cases = owner_access_allowed(
        {"user_id": identity.user_id, "email": identity.email},
        os.environ.get("TRADING_DESK_OWNER_EMAIL", ""),
    ) and request.query_params.get("include_cases", "false").lower() == "true"
    pagination = {}
    if "case_offset" in request.query_params or "case_limit" in request.query_params:
        try:
            pagination = {"case_offset": max(0, int(request.query_params.get("case_offset", "0"))),
                          "case_limit": max(1, min(50, int(request.query_params.get("case_limit", "50"))))}
        except ValueError:
            raise HTTPException(status_code=422, detail="Case pagination must use integers.")
    return _run(request, api_repository.calibration, identity.user_id, include_cases=include_cases, **pagination)


@app.get("/v1/operator/engine-updates")
def engine_updates(request: Request, identity: OwnerIdentity):
    return _run(request, api_repository.engine_updates)


@app.get("/v1/operator/performance")
def performance(request: Request, identity: OwnerIdentity):
    return _run(request, api_repository.performance)


@app.post("/v1/operator/validation/plans")
def validation_plan(request: Request, identity: OwnerIdentity, plan: dict[str, Any]):
    if not isinstance(plan.get('session'),str):
        raise HTTPException(status_code=422,detail='A complete-policy session is required')
    return _run(request, api_repository.record_validation_plan, plan)


@app.get('/v1/operator/performance/tracker')
def performance_tracker(request: Request, identity: OwnerIdentity):
    return _run(request,api_repository.performance_tracker)


@app.get('/v1/operator/performance/tracker.csv')
def performance_tracker_csv(request: Request, identity: OwnerIdentity):
    content=_run(request,api_repository.performance_tracker_csv)
    return Response(content=content,media_type='text/csv',headers={'Content-Disposition':'attachment; filename="market-performance.csv"'})


@app.get("/v1/strategies")
def strategies_catalog(request: Request):
    try:
        return strategy_research.catalog()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/2026-ytd")
def strategy_2026_ytd(request: Request):
    try:
        return strategy_coverage.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/data-status")
def strategy_data_status():
    return research_refresh.status()


@app.get("/v1/strategies/january-current")
def january_current(request: Request, start_year: int=2026, end: str|None=None, ledger: bool=False):
    try:
        if not 2026<=start_year<=2100:
            raise ValueError("Choose a supported January start year")
        if end:
            from datetime import date
            date.fromisoformat(end)
        return january_ledger.current(start_year,end,ledger)
    except (ValueError,KeyError,TypeError):
        _http_error(request,422,"research_not_available","Choose a verified January start year and end date within the available research history.")


@app.get("/v1/strategies/january-selection")
def annual_january_selection():
    return annual_january.public_status()


@app.get("/v1/strategies/january-winners")
def january_winners_comparison(request: Request, start_year: int=2001, end_year: int=2025, period: str='history'):
    try:
        return january_comparison.comparison(start_year, end_year, period)
    except ValueError as exc:
        _http_error(request, 422, "invalid_comparison_period", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/momentum-review")
def momentum_review_study(request: Request):
    try:
        return momentum_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/evidence-scorecard")
def reviewed_strategy_scorecard(request: Request):
    import strategy_scorecard
    try:
        return strategy_scorecard.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/academic-stocks-v2")
def academic_stock_study_v2(request: Request):
    try:
        return momentum_research.academic_snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/academic-stocks")
def academic_stock_study(request: Request):
    try:
        return academic_stock_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/published-research/replication")
def reviewed_five_strategy_replication(request: Request):
    try:return five_strategy_replication.snapshot()
    except strategy_research.ResearchUnavailable as exc:_http_error(request,503,"research_unavailable",str(exc))


@app.get("/v1/strategies/published-research")
def published_research_study(request: Request):
    try:
        return published_strategy_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/published-research/detail")
def published_research_detail(request: Request, strategy: str='faber', window: str='common'):
    try:
        return published_strategy_research.detail(strategy, window)
    except ValueError as exc:
        _http_error(request, 422, "invalid_scope", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/valuation-rates")
def valuation_rates_study(request: Request):
    try:
        return valuation_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/pullbacks")
def index_pullback_study(request: Request):
    try:
        return pullback_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/pullbacks/cohorts")
def index_pullback_cohorts(request: Request, ticker: str='QQQ', years: int=3, threshold: int=10, era: str='all'):
    try:
        return pullback_research.cohorts(ticker, years, threshold, era)
    except ValueError as exc:
        _http_error(request, 422, "invalid_scope", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/tqqq-timing")
def tqqq_entry_timing(request: Request):
    try:return tqqq_timing.snapshot()
    except strategy_research.ResearchUnavailable as exc:_http_error(request,503,"research_unavailable",str(exc))

@app.get("/v1/strategies/tqqq-timing/cohorts")
def tqqq_entry_cohorts(request: Request,basis: str="QQQ",horizon: int=5,threshold: int=10,era: str="all"):
    try:return tqqq_timing.cohorts(basis,horizon,threshold,era)
    except ValueError as exc:_http_error(request,422,"invalid_research_scenario",str(exc))
    except strategy_research.ResearchUnavailable as exc:_http_error(request,503,"research_unavailable",str(exc))


@app.get("/v1/strategies/funds")
def fund_strategies(request: Request):
    try:
        return etf_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.post("/v1/strategies/funds/compare-current")
def compare_current_fund_scenario(request: Request, scenario: fund_simulator.FundRequest):
    try:
        return fund_simulator.simulate_current(scenario)
    except (ValueError, strategy_research.ResearchUnavailable) as exc:
        _http_error(request, 422 if isinstance(exc, ValueError) else 503, "invalid_research_scenario" if isinstance(exc, ValueError) else "research_unavailable", str(exc))


@app.post("/v1/strategies/funds/compare")
def compare_fund_scenario(request: Request, scenario: fund_simulator.FundRequest):
    try:
        return fund_simulator.simulate(scenario)
    except ValueError as exc:
        _http_error(request, 422, "invalid_scenario", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/validation")
def final_strategy_validation(request: Request):
    try:
        return standalone_research.review_snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))

@app.get("/v1/strategies/standalone")
def standalone_strategies(request: Request):
    try:
        return standalone_research.snapshot()
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/compare")
def strategies_compare(request: Request, study: str = "restricted", window: str = "2019-2025", funding: str = "monthly", fill: str = "open"):
    try:
        return strategy_research.compare(study=study, window=window, funding=funding, fill=fill)
    except strategy_research.ResearchScopeNotFound as exc:
        _http_error(request, 404, "research_scope_not_found", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/{strategy_id}/periods")
def strategies_periods(request: Request, strategy_id: str, study: str = "restricted", funding: str = "monthly", fill: str = "open"):
    try:
        return strategy_research.periods(strategy_id, study=study, funding=funding, fill=fill)
    except strategy_research.ResearchScopeNotFound as exc:
        _http_error(request, 404, "research_scope_not_found", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))


@app.get("/v1/strategies/{strategy_id}")
def strategy_detail(request: Request, strategy_id: str, study: str = "restricted", window: str = "2019-2025", funding: str = "monthly", fill: str = "open"):
    try:
        return strategy_research.detail(strategy_id, study=study, window=window, funding=funding, fill=fill)
    except strategy_research.ResearchScopeNotFound as exc:
        _http_error(request, 404, "research_scope_not_found", str(exc))
    except strategy_research.ResearchUnavailable as exc:
        _http_error(request, 503, "research_unavailable", str(exc))
