import os
import re
from threading import Lock
import time
from datetime import date
from urllib.parse import urlparse, quote
import requests

from research_apis import record_api_call

try:
    from dotenv import load_dotenv, find_dotenv
    load_dotenv(find_dotenv())
except ImportError:
    pass

# SEC strictly requires User-Agent in format: Sample Company Name AdminContact@<domain>.com
DEFAULT_USER_AGENT = os.getenv("SEC_USER_AGENT", "TheMonroeFund research@themonroefund.com")
SEC_RATE_LIMIT_DELAY = 0.11  # At least 110ms between calls to enforce <= 10 req/sec
MAX_FILING_HTML_CHARS = 10_000_000

_last_request_time = 0.0
_request_lock = Lock()
_cik_cache_lock = Lock()
_cik_cache = {}
_ticker_cache = {}
_session = requests.Session()


class UnknownTicker(ValueError):
    """No exact ticker match was present in the SEC ticker directory."""


def _rate_limited_get(url: str, params: dict = None) -> requests.Response:
    """Execute GET request with SEC User-Agent header, rate limiting, and exponential backoff on 429."""
    global _last_request_time
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in {"www.sec.gov", "data.sec.gov", "efts.sec.gov"}:
        raise ValueError("Only HTTPS SEC endpoints are allowed")
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept-Encoding": "gzip, deflate",
        "Host": urlparse(url).netloc,
    }

    retries = 3
    backoff = 1.0

    for attempt in range(retries):
        with _request_lock:
            elapsed = time.monotonic() - _last_request_time
            if elapsed < SEC_RATE_LIMIT_DELAY:
                time.sleep(SEC_RATE_LIMIT_DELAY - elapsed)
            _last_request_time = time.monotonic()

        record_api_call("SEC EDGAR")
        resp = _session.get(url, headers=headers, params=params, timeout=15, allow_redirects=False)
        if resp.status_code == 429:
            time.sleep(backoff)
            backoff *= 2
            continue
        if 300 <= resp.status_code < 400:
            raise ValueError("SEC redirects are not allowed")
        resp.raise_for_status()
        return resp

    resp.raise_for_status()
    return resp


def tool_cik_lookup(company_name_or_ticker: str) -> str:
    """Maps a company name or ticker to its 10-digit zero-padded CIK using SEC company_tickers.json."""
    target = company_name_or_ticker.strip().upper()
    if not target:
        return ""

    if not _cik_cache:
        with _cik_cache_lock:
            if not _cik_cache:
                url = "https://www.sec.gov/files/company_tickers.json"
                data = _rate_limited_get(url).json()
                lookups = {}
                tickers = {}
                for item in data.values():
                    cik = str(item["cik_str"]).zfill(10)
                    ticker = item["ticker"].upper()
                    tickers[ticker] = cik
                    lookups[ticker] = cik
                    lookups[item["title"].upper()] = cik
                _ticker_cache.update(tickers)
                _cik_cache.update(lookups)

    # Direct match by ticker or company name
    if target in _cik_cache:
        return _cik_cache[target]

    # Partial match on title if not exact
    for name, cik in _cik_cache.items():
        if target in name:
            return cik

    # shortcut: simple substring fallback without fuzzy matching, upgrade to rapidfuzz when typo tolerance is needed
    return ""


def tool_full_text_search(query: str, form_type: str = "10-K", start_date: str = "", *, cik: str = "") -> list:
    """Queries efts.sec.gov to locate filing documents matching keywords and form types."""
    if not isinstance(query, str) or not query.strip() or len(query) > 2000:
        raise ValueError("Search query must contain 1 to 2000 characters")
    if not isinstance(form_type, str) or (form_type and not re.fullmatch(r"[A-Z0-9 /-]{1,32}", form_type)):
        raise ValueError("Invalid SEC form type")
    url = f"https://efts.sec.gov/LATEST/search-index?q={quote(query)}"
    params = {}
    if cik:
        params["ciks"] = _validate_cik(cik)
    if form_type:
        params["forms"] = form_type
    if start_date:
        date.fromisoformat(start_date)
        params.update({"dateRange": "custom", "startdt": start_date, "enddt": date.today().isoformat()})

    resp = _rate_limited_get(url, params=params)
    data = resp.json()
    hits = data.get("hits", {}).get("hits", [])

    results = []
    for hit in hits[:10]:
        src = hit.get("_source", {})
        ciks = src.get("ciks", [])
        hit_ciks = [str(item).zfill(10) for item in ciks]
        if cik and params["ciks"] not in hit_ciks:
            continue
        hit_cik = params["ciks"] if cik else hit_ciks[0] if hit_ciks else ""
        hit_id = hit.get("_id", "")
        file_name = hit_id.split(":", 1)[1] if ":" in hit_id else src.get("file_name", "")
        root_forms = src.get("root_forms", [])
        root_form = root_forms[0] if root_forms else src.get("root_form", "")

        results.append({
            "cik": hit_cik,
            "adsh": src.get("adsh", ""),
            "form": src.get("form", ""),
            "file_date": src.get("file_date", ""),
            "file_name": file_name,
            "root_form": root_form,
            "snippet": re.sub(r"<[^>]+>", "", hit.get("highlight", {}).get("text", [""])[0]) if hit.get("highlight") else ""
        })
    return results



def resolve_cik(ticker: str) -> str:
    """Resolve an exact ticker, rejecting company-name and partial matches."""
    ticker = ticker.strip().upper()
    tool_cik_lookup(ticker)
    if ticker not in _ticker_cache:
        raise UnknownTicker("No company matched. Use a ticker symbol, e.g. 'NVDA'.")
    return _ticker_cache[ticker]


def recent_quarter_ends(cik: str, count: int) -> list[tuple[str, str]]:
    """Read each SEC submissions batch once for both quarterly and annual reports."""
    periods = {}
    for batch in _submission_batches(cik):
        for row in _submission_rows(batch):
            form, end = row["form"], row["report_date"]
            if end and form in ("10-Q", "10-K"):
                if end not in periods or form == "10-K":
                    periods[end] = "q4" if form == "10-K" else "quarter"
        if len(periods) >= count:
            break
    return sorted(periods.items())[-count:]


def _with_filing_item(batch, item: str) -> set[str]:
    return {accession for accession, items in zip(batch["accessionNumber"], batch.get("items", []))
            if item in re.split(r"[,;\s]+", items or "")}


def recent_earnings_filings(cik: str, since: str, limit: int = 2) -> list[dict]:
    """Return recent original Form 8-K earnings releases (Item 2.02)."""
    batch = company_submissions(cik)["filings"]["recent"]
    earnings = _with_filing_item(batch, "2.02")
    return [row for row in _submission_rows(batch)
            if row["form"] == "8-K" and row["filing_date"] >= since and row["accession_number"] in earnings][:limit]


def _validate_cik(cik: str) -> str:
    if not isinstance(cik, str) or not re.fullmatch(r"[0-9]{1,10}", cik) or int(cik) == 0:
        raise ValueError("CIK must contain 1 to 10 digits and be nonzero")
    return cik.zfill(10)


def _validate_filename(filename: str) -> str:
    if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,254}", filename) or ".." in filename:
        raise ValueError("Invalid SEC filename")
    return filename


def company_submissions(cik):
    cik = _validate_cik(cik)
    return _rate_limited_get(f"https://data.sec.gov/submissions/CIK{cik}.json").json()


def _submission_batches(cik, since=""):
    data = company_submissions(cik)["filings"]
    yield data["recent"]
    for entry in sorted(data.get("files", []), key=lambda item: item.get("filingTo", ""), reverse=True):
        if entry.get("filingTo") and entry["filingTo"] < since:
            continue
        filename = _validate_filename(entry["name"])
        yield _rate_limited_get(f"https://data.sec.gov/submissions/{filename}").json()


def _submission_rows(batch):
    columns = zip(batch["form"], batch["filingDate"], batch["accessionNumber"], batch["primaryDocument"], strict=True)
    report_dates = batch.get("reportDate")
    items = batch.get("items")
    return sorted(
        ({"form": form, "filing_date": day, "accession_number": accession, "filename": filename,
          "report_date": report_dates[index] or None if report_dates else None,
          "items": re.findall(r"[1-9]\.[0-9]{2}", items[index] or "") if items and index < len(items) else []}
         for index, (form, day, accession, filename) in enumerate(columns)),
        key=lambda filing: (filing["filing_date"], filing["accession_number"]), reverse=True,
    )


def latest_filing(cik: str, form: str = "10-K") -> dict:
    """Find the latest original filing of the requested form in SEC submissions."""
    cik = _validate_cik(cik)
    if form not in ("10-K", "10-Q"):
        raise ValueError("Form must be 10-K or 10-Q")
    for batch in _submission_batches(cik):
        for filing in _submission_rows(batch):
            if filing["form"] == form and filing["filename"]:
                return {key: filing[key] for key in ("filing_date", "accession_number", "filename")}
    raise ValueError(f"No {form} found for CIK {cik}")


def filing_timeline(cik: str, form: str = "", since: str = "", limit: int = 20, *,
                    until: str = "", item: str = "") -> dict:
    """List recent and archived SEC submissions with a bounded result size."""
    cik = _validate_cik(cik)
    form = form.strip().upper()
    if form and not re.fullmatch(r"[A-Z0-9 /-]{1,32}", form):
        raise ValueError("Invalid SEC form type")
    since = date.fromisoformat(since).isoformat() if since else ""
    until = date.fromisoformat(until).isoformat() if until else ""
    if until and since > until:
        raise ValueError("Filing start date must precede the end date")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Filing limit must be between 1 and 50")
    if item and not re.fullmatch(r"[1-9]\.[0-9]{2}", item):
        raise ValueError("Provide a valid SEC filing item")
    filings = []
    seen = set()
    for batch in _submission_batches(cik, since):
        matching = _with_filing_item(batch, item) if item else None
        for row in _submission_rows(batch):
            if matching is not None and row["accession_number"] not in matching:
                continue
            if ((form and row["form"] != form) or row["filing_date"] < since
                    or (until and row["filing_date"] > until)):
                continue
            accession = _validate_accession(row["accession_number"])
            if accession in seen:
                continue
            if len(filings) == limit:
                return {"cik": cik, "filings": filings, "truncated": True}
            seen.add(accession)
            filename = row["filename"]
            try:
                filename = _archive_filename(filename)
            except ValueError:
                filename = ""
            row.update(filename=filename, url=filing_document_url(cik, accession, filename or None))
            filings.append(row)
    return {"cik": cik, "filings": filings, "truncated": False}


def latest_10k(cik: str) -> dict:
    return latest_filing(cik, "10-K")

def _validate_accession(accession_number: str) -> str:
    if not isinstance(accession_number, str) or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession_number):
        raise ValueError("Invalid SEC accession number")
    return accession_number


def filing_archive_url(cik: str, accession: str) -> str:
    """Build the SEC archive directory URL for a validated filing identity."""
    issuer = int(_validate_cik(cik))
    archive_accession = _validate_accession(accession).replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{issuer}/{archive_accession}"


def _archive_filename(filename: str) -> str:
    """Allow a flat filename or the SEC stylesheet directory used for ownership filings."""
    directory, separator, leaf = filename.rpartition("/")
    if separator and not re.fullmatch(r"xsl[A-Za-z0-9_]+", directory):
        raise ValueError("Invalid SEC directory")
    _validate_filename(leaf)
    return filename


def filing_document_url(cik: str, accession: str, filename: str | None = None) -> str:
    """Build a filing document URL. An omitted filename links to the filing index."""
    folder = filing_archive_url(cik, accession)
    document = _archive_filename(filename) if filename is not None else f"{accession}-index.html"
    return f"{folder}/{document}"


def tool_fetch_filing_text(cik: str, accession_number: str, filename: str) -> str:
    """Download the raw text or HTML of a filing's flat document."""
    return _rate_limited_get(filing_document_url(cik, accession_number, _validate_filename(filename))).text


def validate_filing_html_size(html: str) -> None:
    if len(html) > MAX_FILING_HTML_CHARS:
        raise ValueError("SEC filing HTML exceeds the parser size limit")


def company_facts(cik: str, **json_options) -> dict:
    padded_cik = _validate_cik(cik)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{padded_cik}.json"
    return _rate_limited_get(url).json(**json_options)


def tool_get_financial_facts(cik: str, concept: str) -> dict:
    """Pulls specific numeric XBRL facts (e.g., Revenues, NetIncomeLoss) for a CIK."""
    if not isinstance(concept, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,199}", concept):
        raise ValueError("Invalid financial concept")
    data = company_facts(cik)

    facts = data.get("facts", {})
    # Search us-gaap first, then ifrs-full
    for taxonomy in ["us-gaap", "dei", "ifrs-full"]:
        if taxonomy in facts and concept in facts[taxonomy]:
            item = facts[taxonomy][concept]
            units = item.get("units", {})
            return {
                "label": item.get("label", concept),
                "description": item.get("description", ""),
                "units": {k: v[-5:] for k, v in units.items()}  # Last 5 recent reporting periods
            }

    # shortcut: returns empty dict on unindexed concepts, upgrade to full taxonomy search when needed
    return {}
