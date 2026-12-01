"""Build frontend-ready statement visuals from reported figures."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import re
from typing import Literal

from pydantic import BaseModel

from propose import SYMBOL
import market_data
import sec_client
import sec_earnings
import sec_statements

VisualKind = Literal["table", "bar", "line"]
StatementPeriod = Literal["annual", "quarter", "q4"]

_FORMAT = r"(?:bar|line)\s+(?:chart|graph|plot)|table|chart|graph|graphic|visual(?:ization)?"
# A spoken request can have several comma-separated phrases before the ask.
_START = r"(?:^|[.!?;\n]\s*|,\s*(?=(?:can|could|would|will) you\b))(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
_STOCK_PRICE = re.compile(r"\b(?:stock|share)\s+prices?\b", re.I)
_VISUAL_REQUEST = re.compile(
    _START + r"(?:(?:make|create|draw|generate|render|show|give|provide|return|add|include)\s+"
    r"(?:(?:me|us)\s+)?(?:a\s+)?"
    + rf"(?P<format>{_FORMAT})\b|(?:show|present|summari[sz]e|compare|list|give|put|format|turn|convert)\s+"
    r"[^.!?;\n]{0,200}?\b(?:in|into|as)\s+(?:a\s+)?" + rf"(?P<inline>{_FORMAT})\b(?=\s*(?:$|[.!?;,\n]|with\b))"
    r"|(?P<plot>plot|chart|graph|visuali[sz]e)\s+\w|(?P<short>table|chart|graph)\s+please\b)",
    re.IGNORECASE,
)


def requested_visual(question: str) -> VisualKind | None:
    """Recognize direct visual requests in the current user question."""
    match = _VISUAL_REQUEST.search(question.strip())
    if not match:
        return None
    label = (match["format"] or match["inline"] or match["plot"] or match["short"]).lower()
    if label == "table":
        return "table"
    if label in {"plot", "graphic"} or label.startswith("line") or is_stock_price_request(question):
        return "line"
    return "bar"


def is_stock_price_request(question: str) -> bool:
    return bool(_STOCK_PRICE.search(question))


class VisualSource(BaseModel):
    accession: str
    filed_at: date
    url: str
    role: Literal["reported", "full_year", "nine_months", "year_to_date", "prior_year_to_date"]


class VisualCell(BaseModel):
    value: Decimal | None
    derived: bool = False
    period_start: date | None = None
    sources: list[VisualSource]


class VisualColumn(BaseModel):
    key: str
    label: str


class VisualRow(BaseModel):
    period_end: date
    period: StatementPeriod | Literal["daily"]
    cells: dict[str, VisualCell]


class ResearchVisual(BaseModel):
    kind: VisualKind
    symbol: str
    statement: Literal["income_statement", "balance_sheet", "cash_flow", "stock_price"]
    title: str
    unit: str
    columns: list[VisualColumn]
    rows: list[VisualRow]
    coverage_note: str | None = None


@dataclass
class VisualTurn:
    kind: VisualKind
    visuals: list[ResearchVisual] = field(default_factory=list)
    attempts: int = 0
    stock_price: bool = False


def _fiscal_periods(cik, period, periods, period_ends, fiscal_years):
    if not 1 <= periods <= 8 or len(period_ends) > 8 or len(fiscal_years) > 8:
        raise ValueError("Provide one to eight fiscal periods")
    if period_ends and fiscal_years:
        raise ValueError("Select exact period ends or fiscal years")
    if fiscal_years and any(not 1900 <= year <= 9999 for year in fiscal_years):
        raise ValueError("Provide valid fiscal years")
    ends = sorted({date.fromisoformat(day).isoformat() for day in period_ends})
    if ends and period != "quarter":
        return [(end, period) for end in ends]
    if period == "quarter" and not ends and not fiscal_years:
        return sec_client.recent_quarter_ends(cik, periods)
    # Exact quarter-end requests also need the fiscal-year timeline to identify Q4.
    limit = 50 if period_ends or fiscal_years else periods + 1
    annual = sec_client.filing_timeline(cik, form="10-K", limit=limit)["filings"]
    by_date = {row["report_date"]: ("q4" if period in ("quarter", "q4") else "annual")
               for row in annual if row["report_date"]}
    if period == "quarter":
        if ends:
            return [(end, by_date.get(end, "quarter")) for end in ends]
        quarters = sec_client.filing_timeline(cik, form="10-Q", limit=limit)["filings"]
        for row in quarters:
            if row["report_date"]:
                by_date.setdefault(row["report_date"], "quarter")
    if fiscal_years:
        by_date = {end: kind for end, kind in by_date.items() if date.fromisoformat(end).year in fiscal_years}
        if period == "quarter" and len(by_date) > 8:
            raise ValueError("Select at most eight quarters")
        return sorted(by_date.items())
    return sorted(sorted(by_date.items(), reverse=True)[:periods])


def statement_visual(kind, symbol, statement, line_items, period, periods, period_ends, fiscal_years, currency):
    symbol = symbol.strip().upper()
    if not re.fullmatch(SYMBOL, symbol):
        raise ValueError("Provide a stock ticker")
    if statement not in sec_statements.STATEMENTS:
        raise ValueError("Choose income_statement, balance_sheet, or cash_flow")
    supported = sec_statements.STATEMENTS[statement]
    if len(line_items) > len(supported):
        raise ValueError("Select up to three supported statement lines")
    if any(name not in supported for name in line_items):
        raise ValueError(f"Available lines: {', '.join(supported)}. For other reported figures, read the earnings exhibit.")
    cik = sec_client.resolve_cik(symbol)
    selected = _fiscal_periods(cik, period, periods, period_ends, fiscal_years)
    if not selected:
        raise ValueError("No matching SEC report periods were found")
    latest_quarters = period == "quarter" and not period_ends and not fiscal_years
    # Current-quarter values can arrive after the database's last import.
    series = sec_statements.company_statements(cik, statement, selected, currency,
                                              line_items=line_items, use_database=not latest_quarters)
    rows = []
    for point in series:
        cells = {}
        for name, item in point["lines"].items():
            sources = []
            for source in item.get("sources", []):
                accession = sec_client._validate_accession(source["accession"])
                url = sec_client.filing_document_url(cik, accession)
                sources.append(VisualSource(**source, url=url))
            cells[name] = VisualCell(value=item["value"], derived=item.get("derived", False),
                                     period_start=item.get("period_start"), sources=sources)
        rows.append(VisualRow(period_end=point["period_end"], period=point["period"], cells=cells))
    coverage_note = None
    if latest_quarters and statement == "income_statement" and currency == "USD":
        keys = list(rows[0].cells)
        newer, coverage_note = sec_earnings.newer_quarter(cik, rows[-1].period_end, keys)
        if newer:
            end, values, raw_source = newer
            source = VisualSource(**raw_source)
            cells = {key: VisualCell(value=values.get(key), sources=[source] if key in values else []) for key in keys}
            rows = [*rows, VisualRow(period_end=end, period="quarter", cells=cells)][-periods:]
    if all(cell.value is None for row in rows for cell in row.cells.values()):
        raise ValueError(coverage_note or "No supported statement values were found for the requested periods")
    return ResearchVisual(kind=kind, symbol=symbol, statement=statement, unit=currency,
                          title=f"{symbol} {statement.replace('_', ' ')}",
                          columns=[VisualColumn(key=name, label=name.replace("_", " ").capitalize())
                                   for name in rows[0].cells], rows=rows, coverage_note=coverage_note)



def price_visual(symbol: str, start_date: str, end_date: str) -> ResearchVisual:
    start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    if not 0 <= (end - start).days < 92:
        raise ValueError("Choose a price window of up to 92 calendar days")
    history = market_data.massive_daily_bars(symbol, start.isoformat(), end.isoformat())
    rows = []
    for bar in history["bars"]:
        close = bar.get("close")
        if close is not None:
            rows.append(VisualRow(period_end=bar["date"], period="daily",
                                  cells={"close": VisualCell(value=Decimal(str(close)), sources=[])}))
    if len(rows) < 2:
        raise ValueError("At least two trading days are required")
    symbol = history["ticker"]
    return ResearchVisual(kind="line", symbol=symbol, statement="stock_price", unit="USD",
                          title=f"{symbol} daily closing price",
                          columns=[VisualColumn(key="close", label="Adjusted close")], rows=rows)
