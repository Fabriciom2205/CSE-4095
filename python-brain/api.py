"""Authenticated Monroe Fund API for research, portfolio views, and paper trading."""

import asyncio
from contextlib import aclosing, asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hmac import compare_digest
import json
import logging
import os
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from requests import RequestException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, model_serializer

import alpaca_client
import backtest
import market_data
import portfolio_agent
import portfolio_store
import portfolio_sectors
import sec_client
import voice
from adk_runtime import (
    MIXED_RISK_REQUEST, NEWS_REQUEST, PROPOSAL_TIMEOUT_SECONDS, AdkRuntime, Citation, ProposalEvidenceUnavailable,
)
from portfolio_view import PortfolioView
from propose import SYMBOL, Target, UnitFraction, proposal_breaches
from research_apis import capture_data_apis
from research_visuals import ResearchVisual, VisualKind, VisualTurn, is_stock_price_request, requested_visual
from risk import Position, RiskLimits, concentration
from strategy import Strategy

Symbol = Annotated[str, StringConstraints(pattern=SYMBOL)]
SessionID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
SnapshotID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]
PositiveAmount = Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
Amount = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
CACHE_SECONDS = 15
QUOTE_SECONDS = 120
logger = logging.getLogger(__name__)


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(BaseModel):
    status: str


class Filing(BaseModel):
    cik: str
    accession_number: str
    form: str
    filing_date: date
    report_date: date | None = None
    url: str | None = None
    snippet: str | None = None


class Filings(BaseModel):
    filings: list[Filing]
    truncated: bool


class ResearchRequest(Payload):
    ticker: Symbol | None = None
    question: str = Field(min_length=1, max_length=voice.MAX_QUESTION_LENGTH)
    session_id: SessionID | None = None
    visual: VisualKind | None = Field(default=None, description="Explicitly request a table, bar chart, or line chart.")
    plan_feedback: bool = False


class ResearchResponse(BaseModel):
    session_id: SessionID
    answer: str
    citations: list[Citation]
    data_apis: list[str]
    visuals: list[ResearchVisual] | None = Field(default=None, description="Structured visuals for this turn, when requested and supported by data.")

    @model_serializer(mode="wrap")
    def omit_absent_visuals(self, serialize):
        data = serialize(self)
        if self.visuals is None:
            data.pop("visuals", None)
        return data


class Transcription(BaseModel):
    transcript: str = Field(min_length=1, max_length=voice.MAX_QUESTION_LENGTH)


class Account(BaseModel):
    _external_account_id: str | None = PrivateAttr(default=None)
    environment: str
    status: str
    currency: str
    equity: PositiveAmount
    cash: Decimal | None
    buying_power: Decimal | None


class Holding(BaseModel):
    symbol: str
    asset_class: str
    side: str
    quantity: Decimal
    market_value: Decimal | None
    cost_basis: Decimal
    unrealized_pl: Decimal | None


class Exposure(BaseModel):
    gross_notional: Decimal
    name_weights: dict[str, Decimal]


class Portfolio(BaseModel):
    account: Account
    positions: list[Holding]
    exposure: Exposure | None
    retrieved_at: datetime
    age_seconds: float
    market_freshness: Literal["unknown"] = "unknown"


class PortfolioHistoryPoint(BaseModel):
    timestamp: int
    equity: Decimal
    profit_loss: Decimal | None
    profit_loss_pct: Decimal | None


class PortfolioHistory(BaseModel):
    period: str
    base_value: Decimal | None
    points: list[PortfolioHistoryPoint]


class PaperOrderRequest(Payload):
    symbol: Symbol
    side: Literal["buy", "sell"]
    quantity: Annotated[int, Field(strict=True, ge=1, le=1_000_000)]
    decision_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")


class AgentPaperRunRequest(Payload):
    prompt: str = Field(min_length=1, max_length=voice.MAX_QUESTION_LENGTH)
    symbol: Symbol
    decision_key: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    confirm_paper_only: Literal[True]


class StrategyBacktestRequest(Payload):
    strategy: Strategy
    start: date
    end: date
    initial_cash: PositiveAmount = Decimal(10000)


class Constraints(Payload):
    max_name_weight: UnitFraction | None = None
    max_sector_weight: UnitFraction | None = None
    max_order_notional: Amount | None = None
    max_gross_notional: Amount | None = None
    max_drawdown: UnitFraction | None = None


class ProposalRequest(Payload):
    tickers: list[Symbol] = Field(min_length=1, max_length=10)
    constraints: Constraints
    session_id: SessionID | None = None


class BreachFinding(BaseModel):
    limit: str
    actual: Decimal
    maximum: Decimal
    subject: str | None


class QuoteFreshness(BaseModel):
    symbol: str
    as_of: datetime
    status: Literal["fresh", "stale"]


class Proposals(BaseModel):
    session_id: SessionID
    proposals: list[Target]
    breaches: list[BreachFinding]
    portfolio_retrieved_at: datetime
    portfolio_market_freshness: Literal["unknown"] = "unknown"
    quotes: list[QuoteFreshness]


class BacktestRequest(Payload):
    strategy: Strategy
    snapshot_id: SnapshotID
    initial_cash: PositiveAmount = Decimal(10000)


class Fill(BaseModel):
    symbol: str
    side: Literal["buy", "sell"]
    quantity: int
    price: Decimal
    signal_date: date
    fill_date: date


class EquityPoint(BaseModel):
    date: date
    equity: Decimal


class BacktestBenchmark(BaseModel):
    final_equity: Decimal
    max_drawdown: Decimal
    turnover: Decimal


class BacktestResponse(BaseModel):
    source: str
    input_sha256: str
    start: date
    end: date
    strategy: Strategy
    initial_cash: Decimal
    final_cash: Decimal
    final_equity: Decimal
    max_drawdown: Decimal
    open_positions: dict[str, int]
    fills: list[Fill]
    equity_curve: list[EquityPoint]
    turnover: Decimal
    benchmark: BacktestBenchmark


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def _filings(q, ticker, form):
    cik = sec_client.resolve_cik(ticker) if ticker else ""
    if not q:
        result = sec_client.filing_timeline(cik, form=form)
        return {"filings": [{"cik": cik, **row} for row in result["filings"]], "truncated": result["truncated"]}
    hits = sec_client.tool_full_text_search(q, form_type=form, cik=cik)
    rows = []
    for hit in hits:
        if not hit["adsh"] or not hit["file_date"] or not hit["cik"]:
            continue
        number = sec_client._validate_accession(hit["adsh"])
        filer = sec_client._validate_cik(hit["cik"])
        rows.append(Filing(cik=filer, accession_number=number, form=hit["form"], filing_date=hit["file_date"],
                           url=sec_client.filing_document_url(filer, number), snippet=hit["snippet"]))
    return Filings(filings=rows, truncated=len(hits) == 10)


def _portfolio():
    raw_account = alpaca_client.get_account()
    account = Account.model_validate(raw_account)
    account._external_account_id = raw_account.get("external_account_id")
    positions = [Holding.model_validate(p) for p in alpaca_client.get_positions()]
    exposure = None
    if all(p.market_value is not None for p in positions):
        values = concentration((Position(p.symbol, None, p.market_value) for p in positions), account.equity)
        exposure = Exposure(gross_notional=values.gross_notional, name_weights=values.name_weights)
    return Portfolio(account=account, positions=positions, exposure=exposure,
                     retrieved_at=datetime.now(timezone.utc), age_seconds=0)


def _replay(data: BacktestRequest):
    root = Path(os.getenv("MONROE_SNAPSHOT_DIR", "snapshots")).resolve()
    path = (root / f"{data.snapshot_id}.json").resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Snapshot not found")
    with path.open("rb") as handle:
        raw = handle.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(422, "Snapshot exceeds replay size limit")
    try:
        snapshot = json.loads(raw)
        return backtest.replay(data.strategy, snapshot, data.initial_cash)
    except (json.JSONDecodeError, UnicodeError, ArithmeticError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "The saved snapshot is malformed. Check its file or run a replay from historical data.") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


def create_app(runtime=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        url = os.getenv("MONROE_SESSION_DSN")
        project = os.getenv("GOOGLE_CLOUD_PROJECT")
        app.state.runtime = runtime or (
            AdkRuntime(url, project, os.getenv("GOOGLE_CLOUD_LOCATION", "global")) if url and project else None
        )
        try:
            yield
        finally:
            if runtime is None and app.state.runtime:
                await app.state.runtime.research.close()
                await app.state.runtime.proposals.close()
                await app.state.runtime.sessions.db_engine.dispose()

    app = FastAPI(title="The Monroe Fund API", version="0.1.0", lifespan=lifespan)
    app.state.runtime = runtime
    bearer = HTTPBearer(auto_error=False)
    portfolio_lock = asyncio.Lock()
    cached = None
    cached_at = 0.0

    def authenticate(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        secret = os.getenv("MONROE_API_TOKEN", "")
        if not secret:
            raise HTTPException(503, "API authentication is not configured")
        if not credentials or not compare_digest(credentials.credentials.encode(), secret.encode()):
            raise HTTPException(401, "Invalid bearer token", headers={"WWW-Authenticate": "Bearer"})

    def get_runtime():
        if app.state.runtime is None:
            raise HTTPException(503, "Agent runtime is not configured")
        return app.state.runtime

    async def get_session(service, runner, session_id):
        try:
            return await service.session(runner, session_id)
        except LookupError:
            raise HTTPException(404, "Conversation not found") from None
        except Exception:
            raise HTTPException(503, "Conversation storage unavailable") from None

    async def portfolio_data():
        nonlocal cached, cached_at
        async with portfolio_lock:
            if cached is None or monotonic() - cached_at >= CACHE_SECONDS:
                try:
                    cached = await asyncio.to_thread(_portfolio)
                except ValueError:
                    raise HTTPException(502, "Portfolio data unavailable") from None
                cached_at = monotonic()
            return cached.model_copy(update={"age_seconds": round(monotonic() - cached_at, 3)})

    @app.get("/health", response_model=Health, responses={503: {"model": Health}})
    async def health(response: Response):
        if not os.getenv("MONROE_API_TOKEN") or app.state.runtime is None:
            response.status_code = 503
            return Health(status="not_configured")
        return Health(status="ready")

    auth = [Depends(authenticate)]

    @app.post("/research/transcribe", response_model=Transcription, dependencies=auth,
              openapi_extra={"requestBody": {"required": True, "content": {
                  mime: {"schema": {"type": "string", "format": "binary"}} for mime in sorted(voice.AUDIO_TYPES)
              }}})
    async def transcribe(request: Request, response: Response):
        """Transcribe a recording for the operator to review and submit as a research question."""
        mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if mime not in voice.AUDIO_TYPES:
            raise HTTPException(415, "Unsupported audio format")
        audio = bytearray()
        async for chunk in request.stream():
            if len(audio) + len(chunk) > voice.MAX_AUDIO_BYTES:
                raise HTTPException(413, "Audio recording exceeds 4 MiB")
            audio.extend(chunk)
        if not audio:
            raise HTTPException(422, "Audio recording is empty")
        try:
            transcript = await asyncio.wait_for(
                asyncio.to_thread(voice.transcribe_question, bytes(audio), mime),
                timeout=voice.TRANSCRIPTION_TIMEOUT,
            )
        except TimeoutError:
            raise HTTPException(504, "Transcription timed out. Please record your question again.") from None
        except Exception:
            raise HTTPException(502, "Transcription unavailable") from None
        if not transcript or len(transcript) > voice.MAX_QUESTION_LENGTH:
            raise HTTPException(422, "The recording must contain a short, intelligible question")
        response.headers["Cache-Control"] = "no-store"
        return Transcription(transcript=transcript)

    @app.get("/filings", response_model=Filings, dependencies=auth)
    async def filings(q: Annotated[str, Query(max_length=2000)] = "",
                      ticker: Symbol | None = None,
                      form: Annotated[str, Query(pattern=r"^[A-Z0-9 /-]{0,32}$")] = ""):
        q = q.strip()
        if not q and not ticker:
            raise HTTPException(422, "Provide a keyword query or ticker")
        try:
            return await asyncio.to_thread(_filings, q, ticker, form)
        except Exception:
            raise HTTPException(502, "SEC filings unavailable") from None

    @app.post("/research", response_model=ResearchResponse, dependencies=auth, responses={
        200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}
    })
    async def research(data: ResearchRequest, request: Request):
        """Return JSON, or SSE when Accept is text/event-stream.

        Delta events contain {"text": "..."}; final contains the JSON response
        including session_id, citations, data_apis and any requested visuals; error contains {"detail": "..."}.
        """
        service = get_runtime()
        session_id = await get_session(service, service.research, data.session_id)
        message = (f"Ticker: {data.ticker}\n" if data.ticker else "") + f"Question: {data.question}"
        kind = data.visual or (None if data.plan_feedback else requested_visual(data.question))
        if data.plan_feedback:
            message = (
                "Review this plan as a historical simulation exercise for a beginner. Restate its rules plainly, "
                "explain the biggest assumption or risk and why it matters, and suggest one comparison to test. "
                "The replay supports moving average, momentum, quality/value, and momentum plus news sentiment, "
                "with next-session open fills and an equal-weight buy-and-hold benchmark. Explain which rule fits "
                "or where the replay cannot model the plan. Offer illustrative settings only where useful for the "
                "simulation and identify assumptions in a few short bullets. If a material detail is missing, "
                "ask one focused question. "
                "Do not give personalized allocation or trading advice or claim to have run a replay.\n"
                f"{message}"
            )
        visual = VisualTurn(kind, stock_price=is_stock_price_request(data.question)) if kind else None
        if visual:
            message = f"Requested visual: {visual.kind}\n{message}"
        options = {"visual": visual} if visual else {}
        if not data.plan_feedback:
            if MIXED_RISK_REQUEST.search(data.question):
                options["required_tool"] = "company_risk_sources"
            elif NEWS_REQUEST.search(data.question) and not data.visual:
                options["required_tool"] = "market_news"

        timeout_message = "Phil's research timed out. Try again shortly."

        async def research_events(*, stream=False):
            with capture_data_apis() as data_apis:
                async with aclosing(service.events(service.research, session_id, message,
                                                   stream=stream, **options)) as events:
                    async for event, value in events:
                        if event == "final":
                            answer, citations = value
                            yield event, ResearchResponse(
                                session_id=session_id, answer=answer, citations=citations, data_apis=sorted(data_apis),
                                visuals=visual.visuals if visual and visual.visuals else None,
                            )
                        else:
                            yield event, {"text": value}

        if "text/event-stream" in request.headers.get("accept", ""):
            async def stream():
                try:
                    async with aclosing(research_events(stream=True)) as events:
                        async for event, value in events:
                            payload = value.model_dump(mode="json") if event == "final" else value
                            yield _sse(event, payload)
                except TimeoutError:
                    yield _sse("error", {"detail": timeout_message})
                except Exception:
                    yield _sse("error", {"detail": "Research unavailable"})
            return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
        try:
            async with aclosing(research_events()) as events:
                async for event, value in events:
                    if event == "final":
                        return value
        except TimeoutError:
            raise HTTPException(504, timeout_message) from None
        except Exception:
            raise HTTPException(502, "Research unavailable") from None
        raise HTTPException(502, "Research did not return a response")

    @app.get("/portfolio", response_model=Portfolio, dependencies=auth)
    async def portfolio():
        return await portfolio_data()

    @app.get("/portfolio/history", response_model=PortfolioHistory, dependencies=auth)
    async def portfolio_history(period: Literal["1D", "1W", "1M", "3M", "YTD", "1Y", "ALL"] = "1D"):
        try:
            return await asyncio.to_thread(alpaca_client.get_portfolio_history, period)
        except Exception:
            raise HTTPException(502, "Portfolio history unavailable") from None

    @app.get("/orders", dependencies=auth)
    async def orders(status: Literal["open", "closed", "all"] = "all"):
        try:
            return await asyncio.to_thread(alpaca_client.get_orders, status, 50)
        except Exception:
            raise HTTPException(502, "Broker orders unavailable") from None

    @app.get("/market/quote/{ticker}", dependencies=auth)
    async def market_quote(ticker: Symbol):
        try:
            return await asyncio.to_thread(market_data.finnhub_quote, ticker)
        except Exception:
            raise HTTPException(502, "Market quote unavailable") from None

    @app.get("/market/bars/{ticker}", dependencies=auth)
    async def market_bars(ticker: Symbol, period: Literal["1D", "1W", "1M", "3M", "YTD", "1Y", "ALL"] = "1D"):
        try:
            return await asyncio.to_thread(market_data.massive_price_history, ticker, period)
        except market_data.MarketDataError as error:
            raise HTTPException(error.status, str(error)) from None
        except Exception:
            logger.exception("market_price_history_failed")
            raise HTTPException(502, "Market price history unavailable") from None

    @app.get("/market/search", dependencies=auth)
    async def market_search(q: Annotated[str, Query(min_length=1, max_length=100)]):
        try:
            return await asyncio.to_thread(market_data.massive_ticker_search, q)
        except Exception:
            raise HTTPException(502, "Stock and ETF search unavailable") from None

    @app.get("/market/details/{ticker}", dependencies=auth)
    async def market_details(ticker: Symbol):
        try:
            return await asyncio.to_thread(market_data.massive_ticker_details, ticker)
        except Exception:
            raise HTTPException(502, "Company details unavailable") from None

    @app.post("/orders/paper", dependencies=auth)
    async def paper_order(data: PaperOrderRequest):
        try:
            return await asyncio.to_thread(portfolio_agent.submit_paper_order, data.symbol, data.side,
                                           data.quantity, data.decision_key)
        except ValueError as error:
            message = str(error)
            status = 503 if any(word in message.lower() for word in ("required", "unavailable", "configure")) else 409
            raise HTTPException(status, message) from None

    @app.post("/agent/paper-run", dependencies=auth)
    async def agent_paper_run(data: AgentPaperRunRequest):
        try:
            return await asyncio.to_thread(portfolio_agent.run, data.prompt, execute_paper=True,
                                           symbol=data.symbol, decision_key=data.decision_key)
        except ValueError as error:
            message = str(error)
            status = 503 if any(word in message.lower() for word in ("required", "unavailable", "configure")) else 409
            raise HTTPException(status, message) from None

    @app.post("/strategy/backtest", response_model=BacktestResponse, dependencies=auth)
    async def strategy_backtest(data: StrategyBacktestRequest):
        try:
            snapshot = await asyncio.to_thread(backtest.capture_massive, data.strategy,
                                               data.start.isoformat(), data.end.isoformat())
            return await asyncio.to_thread(backtest.replay, data.strategy, snapshot, data.initial_cash)
        except market_data.MarketDataError as error:
            raise HTTPException(error.status, str(error)) from None
        except RequestException:
            raise HTTPException(502, "SEC filing data could not be loaded. Try again shortly.") from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        except Exception:
            logger.exception("strategy_replay_failed")
            raise HTTPException(502, "Strategy replay unavailable. Try again shortly.") from None

    @app.post("/proposals", response_model=Proposals, dependencies=auth)
    async def proposals(data: ProposalRequest):
        try:
            async with asyncio.timeout(PROPOSAL_TIMEOUT_SECONDS):
                return await build_proposal(data)
        except TimeoutError:
            raise HTTPException(504, "Proposal generation timed out. Try again shortly.") from None

    async def build_proposal(data: ProposalRequest):
        limits = RiskLimits(**data.constraints.model_dump())
        if len(set(data.tickers)) != len(data.tickers):
            raise HTTPException(422, "Proposal symbols must be distinct")
        peak = None
        use_history = limits.max_drawdown is not None and bool(os.getenv("MONROE_PORTFOLIO_READ_DSN"))
        if limits.max_drawdown is not None and not use_history:
            try:
                peak = Decimal(os.getenv("MONROE_PEAK_EQUITY", ""))
                if not peak.is_finite() or peak <= 0:
                    raise InvalidOperation()
            except InvalidOperation:
                raise HTTPException(503, "Trusted historical peak equity is required for drawdown") from None
        service = get_runtime()
        session_id = await get_session(service, service.proposals, data.session_id)
        snapshot = await portfolio_data()
        if snapshot.exposure is None:
            raise HTTPException(422, "A position is missing a market value")

        async def stored_peak(state):
            try:
                return await asyncio.to_thread(portfolio_store.read_peak_equity, state.account.environment,
                                               state.account._external_account_id, state.retrieved_at)
            except ValueError:
                raise HTTPException(503, "Trusted historical peak equity is required for drawdown") from None

        async def stored_sectors(state):
            symbols = set(data.tickers) | {row.symbol for row in state.positions if row.market_value}
            try:
                return await asyncio.to_thread(portfolio_sectors.classifications, symbols)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None

        if use_history:
            peak = await stored_peak(snapshot)
        sectors = await stored_sectors(snapshot) if limits.max_sector_weight is not None else None
        try:
            proposal = await service.proposal(session_id, data.tickers, data.constraints.model_dump(mode="json"))
        except ProposalEvidenceUnavailable as error:
            raise HTTPException(502, str(error)) from None
        except TimeoutError:
            raise
        except Exception as error:
            logger.warning("proposal_generation_failed error=%s", type(error).__name__)
            raise HTTPException(502, "Phil could not produce a proposal that passed validation. Try again shortly.") from None
        state = await portfolio_data()
        if state.exposure is None:
            raise HTTPException(422, "A position is missing a market value")
        if use_history and snapshot.retrieved_at != state.retrieved_at:
            peak = await stored_peak(state)
        if sectors is not None and snapshot.retrieved_at != state.retrieved_at:
            sectors = await stored_sectors(state)
        equity = state.account.equity
        view = PortfolioView(equity, max(equity, peak or equity), tuple(
            Position(row.symbol, None, row.market_value) for row in state.positions
        ))
        findings = proposal_breaches(proposal, view, limits, sectors=sectors)
        now = datetime.now(timezone.utc)
        quotes = [QuoteFreshness(symbol=t.symbol, as_of=t.evidence.market_as_of, status=(
            "fresh" if 0 <= (now - t.evidence.market_as_of).total_seconds() <= QUOTE_SECONDS else "stale"
        )) for t in proposal.targets]
        return Proposals(session_id=session_id, proposals=proposal.targets,
                         breaches=[BreachFinding.model_validate(b, from_attributes=True) for b in findings],
                         portfolio_retrieved_at=state.retrieved_at, quotes=quotes)

    @app.post("/backtest", response_model=BacktestResponse, dependencies=auth)
    def replay(data: BacktestRequest):
        return _replay(data)

    return app


app = create_app()
