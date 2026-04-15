import requests

NSE_QUOTE_URL = "https://www.nseindia.com/api/quote-equity?symbol={}"
NSE_BASE_URL = "https://www.nseindia.com"

_session = None


def _get_session():
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
        })
        # Hit base URL first to get cookies (NSE requires this)
        _session.get(NSE_BASE_URL, timeout=5)
    return _session


def validate_nse_symbol(symbol):
    """Look up a symbol on NSE and return {name, industry} or None."""
    try:
        session = _get_session()
        resp = session.get(NSE_QUOTE_URL.format(symbol.upper()), timeout=5)
        if resp.status_code != 200:
            return None
        data = resp.json()
        info = data.get("info", {})
        name = info.get("companyName", "")
        industry = info.get("industry", "Unknown")
        if not name:
            return None
        return {"name": name, "industry": industry}
    except Exception:
        return None
