"""Offline checks for reported quarterly revenue and deterministic math."""

from datetime import date
import unittest
from unittest.mock import patch

from google.adk.models.google_llm import Gemini
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from adk_runtime import AdkRuntime, USER
from finance_math import finance_calculate
from research_visuals import statement_visual
from sec_earnings import _release_row


PROMPT = "Please tell me NVIDIAs revenue for the last 3 quarters"
RELEASE = "0001045810-26-000088"
EXHIBIT = "q3results.htm"
EXHIBIT_URL = f"https://www.sec.gov/Archives/edgar/data/1045810/{RELEASE.replace('-', '')}/{EXHIBIT}"
FACTS = [
    {"period_end": f"2026-{end}", "period": "quarter",
     "lines": {"revenue": {"value": amount, "sources": [
         {"accession": "0001045810-26-000075", "filed_at": "2026-08-26", "role": "reported"}]},
               "net_income": {"value": None}}}
    for end, amount in [("01-25", "68127000000"), ("04-26", "81615000000"), ("07-26", "96221000000")]
]
INDEX = f"""<table><tr><td>2</td><td>Press release</td>
<td><a href="{EXHIBIT_URL.removeprefix('https://www.sec.gov')}">{EXHIBIT}</a></td><td>EX-99.1</td></tr></table>"""
EARNINGS = """<div>Condensed Consolidated Statements of Income</div><div>(In millions)</div>
<div><table>
<tr><td>Three Months Ended</td><td>Nine Months Ended</td></tr>
<tr><td>October 25,</td><td>October 26,</td></tr>
<tr><td>2026</td><td>2025</td></tr>
<tr><td>Revenue</td><td>$</td><td>115,844</td><td>$</td><td>57,006</td></tr>
<tr><td>Net income</td><td>65,300</td><td>31,910</td></tr>
</table></div>"""
RECONCILIATION = """<table>
<tr><td>Reconciliation of GAAP to Non-GAAP Financial Measures</td></tr>
<tr><td>($ in millions, except per share data)</td></tr>
<tr><td>Three Months Ended</td><td>Nine Months Ended</td></tr>
<tr><td>{month_day},</td><td>October 26,</td></tr>
<tr><td>2026</td><td>2025</td></tr>
<tr><td>GAAP net cash provided by operating activities</td><td>$</td><td>24,077</td></tr>
<tr><td>Free cash flow</td><td>$</td><td>{amount}</td><td>$</td><td>113,672</td></tr>
</table>"""


class CalculationTests(unittest.TestCase):
    def test_dispersion_basis_and_units(self):
        values = ["1%", "2%", "3%"]
        sample = finance_calculate("standard_deviation", values)
        self.assertEqual((sample["value"], sample["unit"], sample["divisor"]), ("1", "percentage points", 2))
        self.assertEqual(finance_calculate("variance", values, "sample")["value"], "1")
        self.assertEqual(finance_calculate("variance", ["2", "4"], "population")["value"], "1")
        self.assertIn("error", finance_calculate("standard_deviation", ["1"]))
        self.assertIn("error", finance_calculate("standard_deviation", ["1%", "0.02"]))

    def test_returns_and_annualization(self):
        self.assertEqual(finance_calculate("compound_return", ["10%", "-10%"])["value"], "-1")
        self.assertEqual(finance_calculate("cagr", ["100", "121"], years="2")["value"], "1E+1")
        self.assertEqual(finance_calculate("annualized_volatility", ["1%", "2%", "3%"],
                                          periods_per_year=4)["value"], "2")

    def test_statement_reader_adds_8k_quarter_for_multiple_income_lines(self):
        filings = [{"accession_number": RELEASE, "filing_date": "2026-11-17"}]
        with patch("sec_earnings.date", wraps=date) as clock, \
             patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.recent_quarter_ends", return_value=[(row["period_end"], row["period"]) for row in FACTS]), \
             patch("sec_client.recent_earnings_filings", return_value=filings), \
             patch("sec_statements.company_statements", return_value=FACTS), \
             patch("sec_client.tool_fetch_filing_text", side_effect=[INDEX, EARNINGS]) as fetch:
            clock.today.return_value = date(2026, 11, 30)
            statement = statement_visual("table", "NVDA", "income_statement", ["revenue", "net_income"],
                                         "quarter", 3, [], [], "USD")
        self.assertEqual([row.period_end.isoformat() for row in statement.rows], ["2026-04-26", "2026-07-26", "2026-10-25"])
        self.assertEqual(statement.rows[-1].cells["revenue"].value, 115844000000)
        self.assertEqual(statement.rows[-1].cells["net_income"].value, 65300000000)
        self.assertEqual(statement.rows[-1].cells["revenue"].sources[0].url, EXHIBIT_URL)
        self.assertIn("Form 8-K", statement.coverage_note)
        self.assertEqual(fetch.call_count, 2)

    def test_release_rows_without_units_are_rejected(self):
        self.assertIsNone(_release_row(EARNINGS.replace("(In millions)", ""),
                                       date(2026, 7, 26), date(2026, 11, 17)))


class ResearchStatementSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_reported_free_cash_flow_uses_earnings_releases_and_survives_late_tool_call(self):
        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        releases = [
            (RELEASE, "2026-11-17", "October 25", "43,777"),
            ("0001045810-26-000073", "2026-08-26", "July 26", "21,341"),
            ("0001045810-26-000051", "2026-05-20", "April 26", "48,554"),
        ]
        filings = [{"accession_number": accession, "filing_date": filed}
                   for accession, filed, _, _ in releases]
        exhibits = {accession: (RECONCILIATION.format(month_day=day, amount=amount),
                                f"https://www.sec.gov/Archives/{accession}")
                    for accession, _, day, amount in releases}
        html, url = exhibits[RELEASE]
        header, continuation = html.split("<tr><td>GAAP net cash")
        exhibits[RELEASE] = (
            f"<div>{header}</table></div><hr><div><table><tr><td>GAAP net cash{continuation}</div>",
            url,
        )
        calls = []

        async def model(self, request, stream=False):
            calls.append(bool(request.config.tools))
            if len(calls) == 1:
                part = types.Part.from_function_call(name="sec_reported_free_cash_flow", args={
                    "symbol": "NVDA", "periods": 3,
                })
            else:
                part = types.Part.from_function_call(name="sec_query_filing_history", args={
                    "symbol": "NVDA", "question": "What was free cash flow?",
                })
            yield LlmResponse(content=types.Content(role="model", parts=[part]))

        session_id = await runtime.session(runtime.research, None)
        with patch.object(Gemini, "generate_content_async", model), \
             patch("sec_client.resolve_cik", return_value="0001045810"), \
             patch("sec_client.recent_earnings_filings", return_value=filings) as listings, \
             patch("sec_earnings.earnings_release", side_effect=lambda _, accession: exhibits[accession]), \
             patch("adk_runtime.RESEARCH_TOOL_CALL_CUTOFF", 1), \
             patch("mcp_server.sec_query_filing_history") as history:
            events = [event async for event in runtime.events(
                runtime.research, session_id, "please provide me with NVIDIAs free cash flow from the past three quarters",
                stream=True,
            )]
        self.assertEqual(calls, [True, False])
        self.assertEqual(listings.call_args.kwargs["limit"], 3)
        history.assert_not_called()
        answer, citations = events[-1][1]
        self.assertIn("2026-10-25 — $43.777 billion", answer)
        self.assertIn("2026-07-26 — $21.341 billion", answer)
        self.assertIn("2026-04-26 — $48.554 billion", answer)
        self.assertNotIn("24.077", answer)
        self.assertEqual({citation.accession for citation in citations}, set(exhibits))

    async def test_financial_questions_use_regular_model_and_statement_tool(self):
        runtime = AdkRuntime("sqlite+aiosqlite:///:memory:", "test", "global")
        self.addAsyncCleanup(runtime.sessions.db_engine.dispose)
        statement = statement_visual_fixture()
        for prompt in (PROMPT, "How did revenue change across NVDA's three most recent fiscal periods?"):
            calls = []

            async def model(self, request, stream=False):
                calls.append(request)
                if len(calls) == 1:
                    part = types.Part.from_function_call(name="sec_statement_data", args={
                        "symbol": "NVDA", "statement": "income_statement", "line_items": ["revenue"],
                        "period": "quarter", "periods": 3,
                    })
                else:
                    part = types.Part(text="The latest amount was $96.221 billion.")
                yield LlmResponse(content=types.Content(role="model", parts=[part]))

            session_id = await runtime.session(runtime.research, None)
            with patch.object(Gemini, "generate_content_async", model), \
                 patch("adk_runtime.statement_visual", return_value=statement) as lookup:
                events = [event async for event in runtime.events(runtime.research, session_id, prompt, stream=True)]
            lookup.assert_called_once()
            self.assertEqual(len(calls), 2)
            self.assertEqual(events[-1][1][1][0].symbol, "NVDA")
            session = await runtime.sessions.get_session(app_name=runtime.research.app_name, user_id=USER,
                                                         session_id=session_id)
            self.assertIn(prompt, session.events[0].content.parts[0].text)


def statement_visual_fixture():
    from research_visuals import ResearchVisual

    return ResearchVisual.model_validate({
        "kind": "table", "symbol": "NVDA", "statement": "income_statement", "title": "Revenue",
        "unit": "USD", "columns": [{"key": "revenue", "label": "Revenue"}],
        "rows": [{"period_end": "2026-07-26", "period": "quarter", "cells": {"revenue": {
            "value": "96221000000", "sources": [{
                "accession": "0001045810-26-000075", "filed_at": "2026-08-26",
                "url": "https://www.sec.gov", "role": "reported",
            }],
        }}}],
    })
