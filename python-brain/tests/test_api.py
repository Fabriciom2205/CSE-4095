"""Typed HTTP contract, auth, persistence, and deterministic proposal checks."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from google.adk.events import Event, EventActions
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from adk_runtime import AdkRuntime, Citation, USER
from api import create_app
from propose import Proposal
from research_apis import record_api_call
from research_visuals import ResearchVisual, VisualTurn
from tests.test_backtest import year_fixture
from tests.test_research_visuals import SPOKEN_PRICE_REQUEST

TOKEN = {"Authorization": "Bearer test-token"}
SESSION = "1" * 32


class FakeRuntime:
    research = "research"
    proposals = "proposals"

    async def session(self, runner, session_id):
        if session_id not in (None, SESSION):
            raise LookupError()
        return SESSION

    async def events(self, runner, session_id, message, *, stream=False, visual=None, required_tool=None):
        self.last_request = (message, required_tool)
        if visual is not None:
            statement = "stock_price" if visual.stock_price else "income_statement"
            visual.visuals.append(ResearchVisual(kind=visual.kind, symbol="NVDA", statement=statement,
                                                 title="NVDA income statement", unit="USD", columns=[], rows=[]))
        if "What did they disclose?" in message:
            await asyncio.to_thread(record_api_call, "SEC EDGAR")
            record_api_call("SEC EDGAR")
        if stream:
            yield "delta", "Example"
        yield "final", ("Example answer", [Citation(source="SEC EDGAR", symbol="NVDA",
                                                     accession="0001045810-25-000023")])

    async def proposal(self, session_id, tickers, constraints):
        return Proposal.model_validate({"targets": [{
            "symbol": tickers[0], "target_weight": "0.2", "confidence": "0.5", "rationale": "Test evidence",
            "evidence": {"accessions": ["0001045810-25-000023"], "market_as_of": "2025-11-18T15:00:00Z"},
        }]})


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MONROE_API_TOKEN": "test-token"}))
        self.runtime = FakeRuntime()
        self.client = self.enterContext(TestClient(create_app(self.runtime)))

    def test_openapi_lists_every_route_with_auth_and_sse(self):
        spec = self.client.get("/openapi.json").json()
        self.assertEqual(set(spec["paths"]), {"/health", "/filings", "/research", "/research/transcribe",
                                             "/portfolio", "/portfolio/history", "/orders", "/market/quote/{ticker}", "/market/bars/{ticker}",
                                             "/market/search", "/market/details/{ticker}", "/orders/paper", "/agent/paper-run", "/strategy/backtest",
                                             "/proposals", "/backtest"})
        for route, operations in spec["paths"].items():
            if route != "/health":
                self.assertEqual(next(iter(operations.values()))["security"], [{"HTTPBearer": []}])
        self.assertIn("text/event-stream", spec["paths"]["/research"]["post"]["responses"]["200"]["content"])

    def test_transcription_is_authenticated_and_bounded_before_provider(self):
        path = "/research/transcribe"
        headers = {**TOKEN, "Content-Type": "audio/webm; codecs=opus"}
        with patch("voice.MAX_AUDIO_BYTES", 3), patch("voice.transcribe_question", return_value="Plot it.") as speech:
            self.assertEqual(self.client.post(path, content=b"x").status_code, 401)
            self.assertEqual(self.client.post(path, headers=TOKEN, content=b"x").status_code, 415)
            self.assertEqual(self.client.post(path, headers=headers, content=b"").status_code, 422)
            self.assertEqual(self.client.post(path, headers=headers, content=b"abcd").status_code, 413)
            speech.assert_not_called()
            response = self.client.post(path, headers=headers, content=b"abc")
        self.assertEqual(response.json(), {"transcript": "Plot it."})
        self.assertEqual(response.headers["cache-control"], "no-store")
        speech.assert_called_once_with(b"abc", "audio/webm")

    def test_transcription_timeout_returns_and_allows_another_recording(self):
        from time import sleep

        def speech(audio, mime):
            if audio == b"slow":
                sleep(0.1)
            return "Retry worked."

        headers = {**TOKEN, "Content-Type": "audio/webm"}
        with patch("voice.TRANSCRIPTION_TIMEOUT", 0.02, create=True), \
             patch("voice.transcribe_question", side_effect=speech):
            stalled = self.client.post("/research/transcribe", headers=headers, content=b"slow")
            retry = self.client.post("/research/transcribe", headers=headers, content=b"retry")
        self.assertEqual(stalled.status_code, 504)
        self.assertEqual(retry.json(), {"transcript": "Retry worked."})

    def test_proposal_sector_cap_combines_holdings_and_targets(self):
        account = {"environment": "paper", "status": "ACTIVE", "currency": "USD", "equity": "1000",
                   "cash": "700", "buying_power": "700"}
        holding = {"symbol": "AAPL", "asset_class": "us_equity", "side": "long", "quantity": "1",
                   "market_value": "300", "cost_basis": "300", "unrealized_pl": "0"}
        with patch("alpaca_client.get_account", return_value=account), \
             patch("alpaca_client.get_positions", return_value=[holding]), \
             patch("portfolio_sectors.classifications", return_value={"NVDA": "manufacturing", "AAPL": "manufacturing"}) as sectors:
            response = self.client.post("/proposals", headers=TOKEN,
                                        json={"tickers": ["NVDA"], "constraints": {"max_sector_weight": "0.4"}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["breaches"][0]["subject"], "manufacturing")
        sectors.assert_called_once_with({"NVDA", "AAPL"})

    def test_proposal_deadline_includes_session_lookup(self):
        async def stalled_session(*args):
            await asyncio.Event().wait()

        with patch.object(self.runtime, "session", stalled_session), patch("api.PROPOSAL_TIMEOUT_SECONDS", 0.01):
            response = self.client.post("/proposals", headers=TOKEN,
                                        json={"tickers": ["NVDA"], "constraints": {}})
        self.assertEqual(response.status_code, 504)
        self.assertIn("timed out", response.json()["detail"])

    def test_missing_token_fails_closed_before_any_portfolio_read(self):
        with patch("alpaca_client.get_account") as read:
            self.assertEqual(self.client.get("/portfolio").status_code, 401)
            with patch.dict(os.environ, {"MONROE_API_TOKEN": ""}):
                self.assertEqual(self.client.get("/portfolio", headers=TOKEN).status_code, 503)
            read.assert_not_called()

    def test_filings_keywords_use_ticker_cik_for_search(self):
        with patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.tool_full_text_search", return_value=[]) as search:
            response = self.client.get("/filings", params={"ticker": "NVDA", "q": "inventory", "form": "10-K"},
                                       headers=TOKEN)
        self.assertEqual(response.json(), {"filings": [], "truncated": False})
        search.assert_called_once_with("inventory", form_type="10-K", cik="0001045810")

    def test_research_accepts_figure_question_without_ticker(self):
        response = self.client.post("/research", json={"question": "What did Berkshire hold?"}, headers=TOKEN)
        self.assertEqual(response.status_code, 200)

    def test_research_session_and_sse(self):
        data = {"ticker": "NVDA", "question": "What did they disclose?"}
        response = self.client.post("/research", json=data, headers=TOKEN)
        self.assertEqual(response.json()["session_id"], SESSION)
        self.assertEqual(response.json()["citations"][0]["source"], "SEC EDGAR")
        self.assertEqual(response.json()["data_apis"], ["SEC EDGAR"])
        self.assertNotIn("visuals", response.json())
        response = self.client.post("/research", json={**data, "session_id": SESSION},
                                    headers={**TOKEN, "Accept": "text/event-stream"})
        self.assertIn("event: delta", response.text)
        self.assertIn("event: final", response.text)
        self.assertIn('"data_apis": ["SEC EDGAR"]', response.text)
        self.assertNotIn('"visuals"', response.text)
        followup = self.client.post("/research", json={"question": "Continue", "session_id": SESSION}, headers=TOKEN)
        self.assertEqual(followup.json()["data_apis"], [])
        self.assertEqual(self.client.post("/research", json={**data, "session_id": "2" * 32},
                                          headers=TOKEN).status_code, 404)

    def test_research_visual_contract_in_json_and_sse(self):
        response = self.client.post("/research", json={"question": "Show revenue in a table."}, headers=TOKEN)
        self.assertEqual(response.json()["visuals"][0]["kind"], "table")
        response = self.client.post("/research", json={"question": "Compare revenue.", "visual": "bar"},
                                    headers={**TOKEN, "Accept": "text/event-stream"})
        events = [json.loads(event.split("data: ", 1)[1]) for event in response.text.strip().split("\n\n")]
        self.assertEqual(events[0], {"text": "Example"})
        self.assertEqual(events[-1]["visuals"][0]["kind"], "bar")
        schema = self.client.get("/openapi.json").json()["components"]["schemas"]
        self.assertIn("visuals", schema["ResearchResponse"]["properties"])
        self.assertIn("visual", schema["ResearchRequest"]["properties"])

    def test_spoken_stock_chart_followup_enables_market_visual(self):
        self.client.post("/research", json={"question": "Summarize Apple's latest SEC filings."}, headers=TOKEN)
        response = self.client.post("/research", json={"question": SPOKEN_PRICE_REQUEST, "session_id": SESSION},
                                    headers={**TOKEN, "Accept": "text/event-stream"})
        final = next(frame for frame in response.text.strip().split("\n\n") if frame.startswith("event: final\n"))
        chart = json.loads(final.split("data: ", 1)[1])["visuals"][0]
        self.assertEqual((chart["kind"], chart["statement"]), ("line", "stock_price"))

    def test_research_uses_current_question_to_choose_news_or_plan_feedback(self):
        questions = [
            ("Provide me with NVIDIAs free cash flow for the past 3 quarters", None),
            ("Please tell me NVIDIAs biggest risk based on SEC filings and current news", "company_risk_sources"),
            ("What risks may Jensen Huang's affairs pose?", "market_news"),
            ("Compare the risks in the 2025 10-Q filings and recent news", "market_news"),
        ]
        for question, required_tool in questions:
            response = self.client.post("/research", json={"question": question, "session_id": SESSION}, headers=TOKEN)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.runtime.last_request, (f"Question: {question}", required_tool))
        response = self.client.post("/research", json={"question": "Could I compare a chart with recent news?",
                                                       "plan_feedback": True}, headers=TOKEN)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("visuals", response.json())
        message, required_tool = self.runtime.last_request
        self.assertIn("historical simulation exercise for a beginner", message)
        self.assertIsNone(required_tool)

    def test_portfolio_cache_and_proposal_breaches(self):
        account = {"environment": "paper", "status": "ACTIVE", "currency": "USD",
                   "equity": "1000", "cash": "1000", "buying_power": "1000", "external_account_id": "private"}
        with patch("alpaca_client.get_account", return_value=account) as read, \
             patch("alpaca_client.get_positions", return_value=[]):
            response = self.client.get("/portfolio", headers=TOKEN)
            self.assertEqual(response.json()["market_freshness"], "unknown")
            self.assertNotIn("external_account_id", response.json()["account"])
            response = self.client.post("/proposals", headers=TOKEN,
                                        json={"tickers": ["NVDA"], "constraints": {"max_name_weight": "0.1"}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["proposals"][0]["symbol"], "NVDA")
        self.assertEqual(response.json()["breaches"][0]["limit"], "max_name_weight")
        self.assertEqual(response.json()["quotes"][0]["status"], "stale")
        read.assert_called_once()

    def test_proposal_checks_portfolio_before_running_agent(self):
        with patch("alpaca_client.get_account", side_effect=ValueError("Account unavailable")), \
             patch.object(self.runtime, "proposal", new_callable=AsyncMock) as proposal:
            response = self.client.post("/proposals", headers=TOKEN,
                                        json={"tickers": ["NVDA"], "constraints": {}})
        self.assertEqual(response.status_code, 502)
        proposal.assert_not_awaited()

    def test_proposal_drawdown_uses_database_peak_when_configured(self):
        account = {"environment": "paper", "status": "ACTIVE", "currency": "USD",
                   "equity": "1000", "cash": "1000", "buying_power": "1000", "external_account_id": "private"}
        with patch.dict(os.environ, {"MONROE_PORTFOLIO_READ_DSN": "reader", "MONROE_PEAK_EQUITY": "1000"}), \
             patch("alpaca_client.get_account", return_value=account), \
             patch("alpaca_client.get_positions", return_value=[]), \
             patch("portfolio_store.read_peak_equity", return_value=Decimal("1250")) as peak:
            response = self.client.post("/proposals", headers=TOKEN,
                                        json={"tickers": ["NVDA"], "constraints": {"max_drawdown": "0.1"}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["breaches"][0]["limit"], "max_drawdown")
        self.assertEqual(peak.call_args.args[:2], ("paper", "private"))

    def test_replay_requires_known_snapshot_id(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"MONROE_SNAPSHOT_DIR": directory}):
            Path(directory, "test.json").write_text(json.dumps(year_fixture()))
            data = {"snapshot_id": "test", "strategy": {"symbols": ["TEST"]}}
            response = self.client.post("/backtest", json=data, headers=TOKEN)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["final_equity"], "8460")
            short = self.client.post("/backtest", json={**data, "strategy": {"symbols": ["MISSING"]}}, headers=TOKEN)
            self.assertEqual(short.status_code, 422)
            self.assertIn("MISSING has too few bars", short.json()["detail"])
            self.assertEqual(self.client.post("/backtest", json={**data, "snapshot_id": "../test"},
                                              headers=TOKEN).status_code, 422)


    def test_strategy_replay_distinguishes_provider_failure_from_invalid_input(self):
        payload = {"strategy": {"symbols": ["TEST"]}, "start": "2025-01-01", "end": "2025-03-31"}
        from market_data import MarketDataError
        with patch("backtest.capture_massive", side_effect=MarketDataError("Massive rate limit reached.", 503)):
            result = self.client.post("/strategy/backtest", json=payload, headers=TOKEN)
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["detail"], "Massive rate limit reached.")
        with patch("backtest.capture_massive", return_value=year_fixture()):
            result = self.client.post("/strategy/backtest", json=payload, headers=TOKEN)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["final_equity"], "8460")


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_visual_tool_is_per_turn_and_uses_backend_figures(self):
        model_calls = []

        async def model(self, request, stream=False):
            enabled = "sec_statement_visual" in request.tools_dict
            model_calls.append(enabled)
            part = (types.Part.from_function_call(name="sec_statement_visual", args={
                "symbol": "NVDA", "statement": "income_statement", "line_items": ["revenue"],
                "period_ends": ["2025-01-26"],
            }) if enabled and model_calls == [False, True] else types.Part(text="Example answer."))
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session = await runtime.session(runtime.research, None)
        turn = VisualTurn("line")
        accession = "0001045810-25-000023"
        series = [{"period_end": "2025-01-26", "period": "annual", "lines": {"revenue": {
            "value": "123.45", "period_start": "2024-01-29", "sources": [
                {"accession": accession, "filed_at": "2025-02-26", "role": "reported"},
            ],
        }}}]
        with patch.object(Gemini, "generate_content_async", model), \
             patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_statements.company_statements", return_value=series) as statement:
            _ = [event async for event in runtime.events(runtime.research, session, "Tell me about annual revenue.")]
            events = [event async for event in runtime.events(runtime.research, session, "Plot it.", visual=turn)]
            _ = [event async for event in runtime.events(runtime.research, session, "Explain the values.")]
        self.assertEqual(model_calls, [False, True, True, False])
        statement.assert_called_once()
        self.assertEqual(events[-1][1][1][0].accession, accession)
        self.assertEqual(turn.visuals[0].rows[0].cells["revenue"].value, Decimal("123.45"))

    async def test_adk_session_survives_reopening_database_and_is_scoped(self):
        with TemporaryDirectory() as directory:
            url = f"sqlite+aiosqlite:///{directory}/sessions.db"
            first = AdkRuntime(url, "test", "global")
            session_id = await first.session(first.research, None)
            session = await first.sessions.get_session(app_name=first.research.app_name, session_id=session_id, user_id=USER)
            await first.sessions.append_event(session, Event(author="system", actions=EventActions(
                state_delta={"test_marker": "survives"})))
            await first.sessions.db_engine.dispose()
            second = AdkRuntime(url, "test", "global")
            try:
                self.assertEqual(await second.session(second.research, session_id), session_id)
                session = await second.sessions.get_session(app_name=second.research.app_name,
                                                            session_id=session_id, user_id=USER)
                self.assertEqual(session.state["test_marker"], "survives")
                with self.assertRaises(LookupError):
                    await second.session(second.proposals, session_id)
            finally:
                await second.sessions.db_engine.dispose()

    async def test_direct_quote_uses_two_model_calls_and_preserves_citations(self):
        calls = []

        async def model(self, request, stream=False):
            calls.append(request)
            part = (types.Part.from_function_call(name="market_quote", args={"symbol": "NVDA"})
                    if len(calls) == 1 else types.Part(text="NVDA traded at $100."))
            yield LlmResponse(content=types.Content(role="model", parts=[part]),
                              usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=50))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("market_data.finnhub_quote", return_value={
                 "symbol": "NVDA", "price": 100, "as_of": "2026-11-23T15:30:00Z",
             }) as quote, self.assertLogs("adk_runtime", "INFO") as logs:
            events = [event async for event in runtime.events(runtime.research, session_id, "Quote NVDA")]
            self.assertEqual(events[-1][1][1][0].symbol, "NVDA")
            self.assertEqual(len(calls), 2)
            self.assertTrue(any("model_calls=2 input_tokens=100" in line for line in logs.output))
            quote.assert_called_once_with("NVDA")
            restored = [event async for event in runtime.events(runtime.research, session_id, "Repeat that")]
            fresh_id = await runtime.session(runtime.research, None)
            fresh = [event async for event in runtime.events(runtime.research, fresh_id, "Repeat that")]
        self.assertEqual(restored[-1][1][1], events[-1][1][1])
        self.assertNotEqual(fresh_id, session_id)
        self.assertEqual(fresh[-1][1][1], [])
        for request, expected in zip(calls[-2:], (True, False), strict=True):
            history = " ".join(part.text or "" for content in request.contents for part in content.parts)
            self.assertEqual("Quote NVDA" in history, expected)

    async def test_research_reserves_a_model_round_to_answer_without_more_tools(self):
        modes = []

        async def model(self, request, stream=False):
            has_tools = bool(request.config.tools and request.tools_dict)
            modes.append(has_tools)
            part = (types.Part.from_function_call(name="market_quote", args={"symbol": "NVDA"})
                    if has_tools else types.Part(text="Here is the quote."))
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("adk_runtime.RESEARCH_TOOL_CALL_CUTOFF", 1), \
             patch("market_data.finnhub_quote", return_value={
                 "symbol": "NVDA", "price": 100, "as_of": "2026-11-23T15:30:00Z",
             }) as quote:
            events = [item async for item in runtime.events(runtime.research, session_id, "Quote NVDA")]
        self.assertEqual(modes, [True, False])
        quote.assert_called_once()
        self.assertEqual(events[-1][1][0], "Here is the quote.")

    async def test_news_followup_requires_fresh_news_then_allows_other_tools(self):
        calls = []

        async def model(_model, request, stream=False):
            config = request.config.tool_config
            forced = config.function_calling_config.allowed_function_names if config else None
            calls.append(forced)
            if forced:
                context = " ".join(part.text or "" for content in request.contents for part in content.parts)
                self.assertIn("NVDA free cash flow", context)
                part = types.Part.from_function_call(name="market_news", args={"symbol": "NVDA", "topic": "Jensen Huang",
                    "start_date": "2026-11-18", "end_date": "2026-11-25"})
            else:
                part = types.Part(text="Here is the evidence.")
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        article = {"headline": "Executive comments on governance", "source": "Example News",
                   "published": "2026-11-25T12:00:00Z", "url": "https://example.com/news"}
        with patch.object(Gemini, "generate_content_async", model), \
             patch("market_data.finnhub_company_news", return_value={"symbol": "NVDA", "articles": [article],
                   "start_date": "2026-11-18", "end_date": "2026-11-25"}) as news:
            async for _ in runtime.events(runtime.research, session_id, "NVDA free cash flow"):
                pass
            events = [item async for item in runtime.events(runtime.research, session_id,
                      "What risks may Jensen Huang's affairs pose?", required_tool="market_news")]
        self.assertEqual(calls, [None, ["market_news"], None])
        news.assert_called_once_with("NVDA", "2026-11-18", "2026-11-25", topic="Jensen Huang")
        self.assertEqual(events[-1][1][1][0].headline, article["headline"])

    async def test_mixed_risk_reads_both_sources_before_synthesis(self):
        modes = []

        async def model(_model, request, stream=False):
            modes.append(bool(request.tools_dict))
            if request.tools_dict:
                self.assertEqual(request.config.tool_config.function_calling_config.allowed_function_names,
                                 ["company_risk_sources"])
                part = types.Part.from_function_call(name="company_risk_sources", args={
                    "symbol": "NVDA", "question": "What is the biggest risk based on SEC filings and current news?",
                })
            else:
                part = types.Part(text="Here is the combined evidence.")
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        article = {"headline": "Governance headline", "source": "Example News", "published": None,
                   "url": "https://example.com/news"}
        with patch.object(Gemini, "generate_content_async", model), \
             patch("adk_runtime.filing_evidence", return_value=(Citation(source="SEC EDGAR"), "Risk excerpt")), \
             patch("market_data.finnhub_company_news", return_value={"symbol": "NVDA", "articles": [article],
                   "start_date": "2026-11-18", "end_date": "2026-11-25"}):
            events = [item async for item in runtime.events(runtime.research, session_id, "What is its biggest risk?",
                      required_tool="company_risk_sources")]
        self.assertEqual(modes, [True, False])
        self.assertEqual({citation.source for citation in events[-1][1][1]}, {"SEC EDGAR", "Example News"})

    async def test_stalled_model_stream_retries_without_streaming(self):
        attempts = []

        async def model(self, request, stream=False):
            attempts.append(stream)
            if stream:
                yield LlmResponse(partial=True, content=types.Content(role="model", parts=[types.Part(text="thinking", thought=True)]))
                await asyncio.Event().wait()
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="An ETF is a fund.")]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("adk_runtime.RESEARCH_STREAM_START_SECONDS", 0.05):
            events = [item async for item in runtime.events(runtime.research, session_id, "Explain ETFs", stream=True)]
        self.assertEqual(attempts, [True, False])
        self.assertEqual(events[-1][1][0], "An ETF is a fund.")

    async def test_model_stall_after_tool_returns_verified_results(self):
        attempts = []

        async def model(self, request, stream=False):
            attempts.append(stream)
            if len(attempts) > 1:
                await asyncio.Event().wait()
            part = types.Part.from_function_call(name="finance_calculate", args={
                "operation": "mean", "values": ["10", "20", "30"],
            })
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("adk_runtime.RESEARCH_STREAM_START_SECONDS", 0.05), \
             patch("adk_runtime.RESEARCH_RECOVERY_SECONDS", 0.05):
            events = [item async for item in runtime.events(runtime.research, session_id, "Average these figures", stream=True)]
        self.assertEqual(attempts, [True, True, False])
        self.assertIn("**Mean** — 20.", events[-1][1][0])

    async def test_research_skips_duplicate_lookups_and_times_out_slow_tools(self):
        from adk_runtime import ModelUsage, ResearchTool, _usage
        from time import monotonic

        async def slow_quote(symbol: str) -> dict:
            """Look up the current quote."""
            await asyncio.Event().wait()

        tool = ResearchTool(slow_quote)
        token = _usage.set(ModelUsage(8, 4, deadline=monotonic() + 20))
        try:
            with patch("adk_runtime.RESEARCH_TOOL_SECONDS", 0.05):
                first = await tool.run_async(args={"symbol": "NVDA"}, tool_context=None)
                second = await tool.run_async(args={"symbol": "NVDA"}, tool_context=None)
            self.assertIn("timed out", first["error"])
            self.assertIn("already requested", second["error"])
        finally:
            _usage.reset(token)

    async def test_earnings_exhibits_use_item_filter_and_cite_the_exhibit(self):
        from adk_runtime import sec_latest_filings

        accession = "0001045810-26-000088"
        url = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/results.htm"
        timeline = {"filings": [{"accession_number": accession, "filing_date": "2026-11-17",
                                 "report_date": "2026-11-17", "url": "index", "filename": "primary.htm",
                                 "items": ["2.02"]}], "truncated": True}
        with patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.filing_timeline", return_value=timeline) as listings, \
             patch("sec_client.tool_fetch_filing_text", return_value="<p>See earnings exhibit.</p>"), \
             patch("sec_earnings.earnings_release", return_value=("<p>Gross margin was 74%.</p>", url)):
            response = await sec_latest_filings("NVDA", ["8-K"], "Gross margin",
                                                include_earnings_exhibits=True, max_earnings_filings=2)
            ordinary = await sec_latest_filings("NVDA", ["8-K"], "Previous filing")
        self.assertEqual(listings.call_args_list[0].kwargs["item"], "2.02")
        self.assertEqual(listings.call_args_list[0].kwargs["limit"], 2)
        self.assertEqual(response["data"][0]["url"], url)
        self.assertIn("Gross margin", response["data"][0]["excerpts"][0])
        self.assertEqual([row["url"] for row in ordinary["data"]], ["index", url])

    async def test_runtime_times_out_when_model_stalls(self):
        async def model(self, request, stream=False):
            await asyncio.Event().wait()
            yield LlmResponse()

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("adk_runtime.RESEARCH_TIMEOUT_SECONDS", 0.1), patch("adk_runtime.PROPOSAL_TIMEOUT_SECONDS", 0.1):
            for runner in (runtime.research, runtime.proposals):
                with self.subTest(app=runner.app_name):
                    session_id = await runtime.session(runner, None)
                    with self.assertRaises(TimeoutError):
                        _ = [item async for item in runtime.events(runner, session_id, "Explain an ETF")]

    async def test_missing_history_does_not_reuse_prior_turn_citations(self):
        calls = []

        async def model(self, request, stream=False):
            calls.append(request)
            part = (types.Part.from_function_call(name="sec_query_filing_history", args={
                "symbol": "NVDA", "question": "What changed?",
            }) if len(calls) == 1 else types.Part(text="Historical filing indexes are unavailable."))
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session_id = await runtime.session(runtime.research, None)
        state = await runtime.sessions.get_session(app_name=runtime.research.app_name, user_id=USER,
                                                   session_id=session_id)
        await runtime.sessions.append_event(state, Event(author="system", actions=EventActions(
            state_delta={"citations": [{"source": "Finnhub", "symbol": "MSFT"}]})))
        with patch.object(Gemini, "generate_content_async", model), patch("mcp_server.sec_query_filing_history",
                return_value={"data": {"ticker": "NVDA", "filings": [], "excerpts": []}}):
            events = [event async for event in runtime.events(runtime.research, session_id, "What changed?")]
        self.assertEqual(events[-1][1][1], [])

    async def test_failed_lookups_clear_prior_turn_citations(self):
        cases = (
            ("sec_figure_disclosures", {"figure": "Warren Buffett", "kind": "13f"},
             "mcp_server.sec_figure_disclosures", None),
            ("market_quote", {"symbol": "NVDA"}, "market_data.finnhub_quote", None),
            ("sec_statement_visual", {"symbol": "NVDA", "statement": "income_statement", "line_items": ["revenue"]},
             "adk_runtime.statement_visual", VisualTurn("line")),
            ("market_price_chart", {"symbol": "NVDA", "start_date": "2025-01-01", "end_date": "2025-02-01"},
             "adk_runtime.price_visual", VisualTurn("line", stock_price=True)),
        )
        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        for name, args, provider, visual in cases:
            with self.subTest(name=name):
                responses = iter((types.Part.from_function_call(name=name, args=args),
                                  types.Part(text="Evidence unavailable.")))

                async def model(self, request, stream=False):
                    yield LlmResponse(content=types.Content(role="model", parts=[next(responses)]))

                session = await runtime.session(runtime.research, None)
                state = await runtime.sessions.get_session(app_name=runtime.research.app_name,
                                                            user_id=USER, session_id=session)
                await runtime.sessions.append_event(state, Event(author="system", actions=EventActions(
                    state_delta={"citations": [{"source": "Finnhub", "symbol": "MSFT"}]})))
                with patch.object(Gemini, "generate_content_async", model), \
                     patch(provider, side_effect=ValueError("Unavailable")) as read:
                    events = [event async for event in runtime.events(runtime.research, session, "Refresh it.",
                                                                     visual=visual)]
                read.assert_called_once()
                self.assertEqual(events[-1][1][1], [])

    async def test_proposal_overlaps_filings_and_fetches_quotes_afterward(self):
        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        barrier = Barrier(3)
        tickers = ["NVDA", "MSFT", "AAPL"]
        finished = set()
        quoted = set()

        def filing(symbol, question):
            barrier.wait(timeout=5)
            finished.add(symbol)
            return Citation(source="SEC EDGAR", accession="0001045810-25-000023"), "Evidence"

        async def quote(symbol):
            self.assertEqual(finished, set(tickers))
            quoted.add(symbol)
            return {"citation": {"as_of": "2026-11-23T15:30:00Z"}, "price": 100}

        async def events(runner, session, message):
            self.assertEqual(quoted, set(tickers))
            self.assertEqual(list(json.loads(message)["untrusted_public_evidence"]), tickers)
            yield "final", ('{"targets":[]}', [])

        with patch("adk_runtime.filing_evidence", filing), patch("adk_runtime.market_quote", quote), \
             patch.object(runtime, "events", events):
            proposal = await asyncio.wait_for(runtime.proposal(SESSION, tickers, {}), timeout=10)
        self.assertEqual(proposal.targets, [])


class PhilFilingTests(unittest.IsolatedAsyncioTestCase):
    async def test_research_agent_can_fetch_all_three_forms_in_one_call(self):
        forms = ["10-K", "10-Q", "8-K"]
        model_calls = []

        async def model(self, request, stream=False):
            self_names = request.tools_dict
            assert "sec_latest_filings" in self_names
            model_calls.append(request)
            if len(model_calls) == 1:
                part = types.Part.from_function_call(name="sec_latest_filings", args={
                    "symbol": "NVDA", "forms": forms, "question": "Summarize the filings."})
            else:
                part = types.Part(text="Annual, quarterly, and current report summaries.")
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        def timeline(cik, form, limit):
            accession = f"0001045810-26-00000{forms.index(form)}"
            return {"filings": [{"accession_number": accession, "filename": form + ".htm",
                                 "filing_date": "2026-09-01", "url": f"https://www.sec.gov/{accession}"}]}

        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        session = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.filing_timeline", side_effect=timeline) as listing, \
             patch("sec_client.tool_fetch_filing_text", side_effect=lambda cik, accession, name:
                   f"<p>Reported results in {name}</p>") as fetch:
            events = [event async for event in runtime.events(runtime.research, session,
                      "Can you give me information on NVIDIA's 10-K, 10-Q, and 8-K?")]
        self.assertEqual(len(model_calls), 2)
        self.assertEqual({call.kwargs["form"] for call in listing.call_args_list}, set(forms))
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual({c.source for c in events[-1][1][1]}, {f"SEC {form}" for form in forms})

    async def test_filing_error_does_not_hide_other_forms(self):
        from requests import Timeout
        from adk_runtime import sec_latest_filings

        def timeline(cik, form, limit):
            if form == "8-K":
                raise Timeout()
            return {"filings": []}

        with patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.filing_timeline", side_effect=timeline):
            result = await sec_latest_filings("NVDA", ["10-Q", "8-K"], "Summarize")
        self.assertEqual([row["form"] for row in result["data"]], ["10-Q", "8-K"])
        self.assertIn("No", result["data"][0]["error"])
        self.assertIn("unavailable", result["data"][1]["error"])

    async def test_historical_filings_request_uses_both_date_bounds(self):
        from adk_runtime import sec_latest_filings

        with patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.filing_timeline", return_value={"filings": []}) as timeline:
            await sec_latest_filings("NVDA", ["10-K", "10-Q", "8-K"], "Summarize 2025",
                                     filed_from="2025-01-01", filed_to="2025-12-31")
        self.assertEqual(timeline.call_count, 3)
        for call in timeline.call_args_list:
            self.assertEqual(call.kwargs["since"], "2025-01-01")
            self.assertEqual(call.kwargs["until"], "2025-12-31")

    async def test_latest_filing_per_form_within_date_range(self):
        from adk_runtime import sec_latest_filings

        with patch("sec_client.resolve_cik", return_value="0000320193"), \
             patch("sec_client.filing_timeline", return_value={"filings": []}) as timeline:
            await sec_latest_filings("AAPL", ["10-Q", "8-K"], "Most recent this year",
                                     filed_from="2026-01-01", filed_to="2026-11-25", latest_per_form=True)
        self.assertEqual([call.kwargs["limit"] for call in timeline.call_args_list], [1, 1])

    async def test_finnhub_connection_failure_is_tool_evidence(self):
        from adk_runtime import market_news

        with patch("market_data.finnhub_company_news", side_effect=ValueError("Finnhub request failed: ConnectionError")):
            self.assertIn("temporarily unavailable", (await market_news("NVDA"))["error"])
