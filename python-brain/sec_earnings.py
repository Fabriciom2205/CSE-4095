"""Read recent quarterly figures from SEC earnings exhibits."""

from datetime import date, datetime, timedelta
from decimal import Decimal
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from requests import RequestException

import sec_client

_LINES = {
    "revenue": {"revenue", "total revenue", "net revenue"},
    "operating_income": {"operating income", "income from operations", "operating income (loss)",
                         "income (loss) from operations"},
    "net_income": {"net income", "net income (loss)", "net loss"},
}


def _table_rows(table):
    rows = [[cell.get_text(" ", strip=True) for cell in row.find_all(("th", "td"), recursive=False)]
            for row in table.find_all("tr")]
    return [[value for value in row if value] for row in rows]


def _release_row(html: str, latest: date | None, filed: date) -> tuple[date, dict[str, Decimal]] | None:
    """Read the next quarter's income figures, or reported free cash flow when latest is None."""
    sec_client.validate_filing_html_size(html)
    lines = _LINES if latest is not None else {"free_cash_flow": {"free cash flow"}}
    heading = (r"consolidated statements? of (?:income|operations)" if latest is not None
               else r"reconciliation of gaap to non-gaap financial measures")
    candidates = {}
    for table in BeautifulSoup(html, "html.parser").find_all("table"):
        rows = _table_rows(table)
        if latest is None and any(row and row[0].casefold() == "free cash flow" for row in rows):
            if not any(row and "months ended" in row[0].casefold() for row in rows):
                # EDGAR exhibits sometimes split a reconciliation at a page break.
                previous = next((node for node in table.parent.find_previous_siblings(limit=5)
                                 if node.get_text(strip=True)), None)
                prior_table = previous.find("table") if previous is not None else None
                if prior_table is not None and re.search(heading, prior_table.get_text(" ", strip=True).casefold()):
                    rows = _table_rows(prior_table) + rows
        for index, row in enumerate(rows):
            if not row or row[0].casefold() != "three months ended":
                continue
            if index + 2 >= len(rows) or not rows[index + 1] or not rows[index + 2]:
                continue
            month_day, year = rows[index + 1][0], rows[index + 2][0]
            try:
                end = datetime.strptime(f"{month_day.rstrip(',')} {year}", "%B %d %Y").date()
            except ValueError:
                continue
            if end > filed or (latest is not None and not 75 <= (end - latest).days <= 105):
                continue
            # Filers may wrap the table in a container separate from its title and unit.
            context = " ".join(" ".join(values) for values in rows[:index]).casefold()
            if not re.search(heading, context):
                context = " ".join(node.get_text(" ", strip=True) for tag in (table, table.parent)
                                   for node in tag.find_previous_siblings(limit=5)).casefold()
            if not re.search(heading, context):
                continue
            scale = re.search(r"\bin (thousands|millions|billions)\b", context)
            if scale is None:
                continue
            multiplier = {"thousands": 10**3, "millions": 10**6, "billions": 10**9}[scale[1]]
            amounts = {}
            usd_marked = False
            for values in rows[index + 3:]:
                if len(values) < 2:
                    continue
                label = values[0].casefold()
                key = next((key for key, names in lines.items() if label in names), None)
                if key is None:
                    continue
                if latest is None and len([value for value in values[1:] if value != "$"]) != len(rows[index + 2]):
                    continue
                amount = "".join(values[1:3]) if values[1] == "$" else values[1]
                if not re.fullmatch(r"\$?(?:[0-9][0-9,]*(?:\.[0-9]+)?|\([0-9][0-9,]*(?:\.[0-9]+)?\))", amount):
                    continue
                usd_marked |= amount.startswith("$")
                amount = amount.removeprefix("$").replace(",", "").replace("(", "-").removesuffix(")")
                value = Decimal(amount) * multiplier
                if label == "net loss":
                    value = -abs(value)
                amounts.setdefault(key, set()).add(value)
            if usd_marked:
                for key, values in amounts.items():
                    candidates.setdefault(end, {}).setdefault(key, set()).update(values)
    if len(candidates) != 1:
        return None
    end, values = candidates.popitem()
    return end, {key: results.pop() for key, results in values.items() if len(results) == 1}


def reported_free_cash_flow(cik: str, filing: dict) -> tuple[date, Decimal, str] | None:
    release = earnings_release(cik, filing["accession_number"])
    if release is None:
        return None
    html, url = release
    quarter = _release_row(html, None, date.fromisoformat(filing["filing_date"]))
    if quarter is not None and "free_cash_flow" in quarter[1]:
        return quarter[0], quarter[1]["free_cash_flow"], url
    return None


def earnings_release(cik: str, accession: str) -> tuple[str, str] | None:
    accession = sec_client._validate_accession(accession)
    folder = urlsplit(sec_client.filing_archive_url(cik, accession)).path + "/"
    index = sec_client.tool_fetch_filing_text(cik, accession, f"{accession}-index.html")
    sec_client.validate_filing_html_size(index)
    links = set()
    for row in BeautifulSoup(index, "html.parser").find_all("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 4 or cells[3].get_text(strip=True).upper() != "EX-99.1":
            continue
        link = cells[2].find("a", href=True)
        if link and link["href"].startswith(folder):
            links.add(sec_client._validate_filename(link["href"][len(folder):]))
    if len(links) != 1:
        return None
    filename = links.pop()
    return sec_client.tool_fetch_filing_text(cik, accession, filename), sec_client.filing_document_url(cik, accession, filename)


def newer_quarter(cik: str, latest: date, line_items: list[str]):
    """Return the next reported quarter, filing source and any coverage note."""
    if date.today() < latest + timedelta(days=75):
        return None, None
    try:
        filings = sec_client.recent_earnings_filings(cik, (latest + timedelta(days=75)).isoformat())
    except RequestException:
        return None, "A check for newer SEC earnings releases was unavailable."

    for filing in filings:
        accession, filed = filing["accession_number"], date.fromisoformat(filing["filing_date"])
        try:
            release = earnings_release(cik, accession)
            if release is None:
                continue
            html, url = release
            quarter = _release_row(html, latest, filed)
        except (ValueError, RequestException):
            continue
        if quarter is not None and any(key in quarter[1] for key in line_items):
            end, values = quarter
            source = {"accession": accession, "filed_at": filed, "url": url, "role": "reported"}
            return (end, values, source), "The newest period uses the earnings release filed with Form 8-K."
    if filings:
        return None, "A newer SEC earnings release was found, but the requested figures could not be verified."
    return None, None
