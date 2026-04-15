"""Price data collector: fetches historical prices via yfinance, computes RSI & 200 DMA."""

import io
import json
import os
from datetime import date, datetime
from decimal import Decimal

import boto3
import yfinance as yf

ANALYSIS_TABLE = os.environ["ANALYSIS_TABLE"]
DATA_BUCKET = os.environ["DATA_BUCKET"]

dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")
table = dynamodb.Table(ANALYSIS_TABLE)


def handler(event, context):
    """Process one or more stock symbols passed in the event."""
    symbols = event.get("symbols", [])
    results = {}
    for symbol in symbols:
        try:
            results[symbol] = collect(symbol)
        except Exception as e:
            results[symbol] = {"error": str(e)}
    return results


def collect(symbol):
    """Fetch price history, compute indicators, store in DynamoDB and S3."""
    today = str(date.today())

    # Staleness check: skip re-collection if data collected within last 2 hours
    existing = _check_staleness(symbol, today)
    if existing:
        return {"symbol": symbol, "date": today, "source": "cached", "message": "Data collected within 2 hours, skipping"}

    ticker = yf.Ticker(f"{symbol}.NS")
    hist = ticker.history(period="1y")

    if hist.empty:
        raise ValueError(f"No price data for {symbol}.NS")

    # Compute indicators
    close = hist["Close"]
    volume = hist["Volume"]

    dma_200 = float(close.rolling(window=200).mean().iloc[-1]) if len(close) >= 200 else float(close.mean())
    rsi = _compute_rsi(close)
    volume_avg_30d = float(volume.tail(30).mean())
    volume_today = float(volume.iloc[-1])
    current_price = float(close.iloc[-1])

    # Stage classification and 200 DMA tracking
    dma_series = close.rolling(window=200).mean() if len(close) >= 200 else close.rolling(window=len(close)).mean()
    days_below_200dma = _count_consecutive_days_below(close, dma_series)
    stage = _classify_stage(close, dma_series)

    # Support/Resistance (multiple levels), ATR, Relative Strength
    support, resistance, support_levels, resistance_levels = _swing_levels(close)
    atr = _compute_atr(hist)
    relative_strength = _relative_strength_vs_nifty(close)

    # DMA 50 for short-term trend
    dma_50 = float(close.rolling(window=50).mean().iloc[-1]) if len(close) >= 50 else None

    # Volume analysis at key levels
    vol_at_break = _volume_at_support_break(close, volume, support) if support else None

    # Collect valuation data from yfinance info
    valuation_data = _collect_valuation_data(ticker)

    today = str(date.today())

    # Store raw CSV in S3
    csv_buffer = io.StringIO()
    hist.to_csv(csv_buffer)
    s3_key = f"prices/{symbol}/{today}.csv"
    s3.put_object(Bucket=DATA_BUCKET, Key=s3_key, Body=csv_buffer.getvalue())

    # Store indicators in DynamoDB
    technical_data = {
        "currentPrice": Decimal(str(round(current_price, 2))),
        "dma200": Decimal(str(round(dma_200, 2))),
        "dma50": Decimal(str(round(dma_50, 2))) if dma_50 else None,
        "rsi": Decimal(str(round(rsi, 2))),
        "volumeAvg30d": Decimal(str(round(volume_avg_30d, 0))),
        "volumeToday": Decimal(str(round(volume_today, 0))),
        "daysBelowDma200": Decimal(str(days_below_200dma)),
        "stage": stage,
        "support": Decimal(str(round(support, 2))) if support else None,
        "resistance": Decimal(str(round(resistance, 2))) if resistance else None,
        "supportLevels": [str(round(s, 2)) for s in support_levels] if support_levels else None,
        "resistanceLevels": [str(round(r, 2)) for r in resistance_levels] if resistance_levels else None,
        "atr": Decimal(str(round(atr, 2))) if atr else None,
        "relativeStrength": relative_strength,
        "volumeAtBreak": vol_at_break,
    }

    # Detect breakout/breakdown events
    events = []
    prev_close = float(close.iloc[-2]) if len(close) > 1 else current_price
    prev_dma = float(dma_series.iloc[-2]) if len(dma_series) > 1 else dma_200
    if prev_close < prev_dma and current_price > dma_200:
        events.append("breakout_above_200dma")
    if prev_close > prev_dma and current_price < dma_200:
        events.append("breakdown_below_200dma")
    if volume_today > volume_avg_30d * 2:
        events.append("volume_spike_2x")
    if rsi < 30:
        events.append("rsi_oversold")
    if rsi > 70:
        events.append("rsi_overbought")
    # Support/resistance break detection
    if support and prev_close > support and current_price < support:
        if volume_today > volume_avg_30d * 1.3:
            events.append("support_broken_high_volume")
        else:
            events.append("support_broken_low_volume")
    if resistance and prev_close < resistance and current_price > resistance:
        if volume_today > volume_avg_30d * 1.3:
            events.append("resistance_broken_high_volume")
        else:
            events.append("resistance_broken_low_volume")
    # DMA 50 crossovers
    if dma_50:
        prev_dma50 = float(close.rolling(window=50).mean().iloc[-2]) if len(close) >= 51 else dma_50
        if prev_close < prev_dma50 and current_price > dma_50:
            events.append("breakout_above_50dma")
        if prev_close > prev_dma50 and current_price < dma_50:
            events.append("breakdown_below_50dma")

    table.update_item(
        Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
        UpdateExpression="SET technicalData = :td, valuationData = :vd, technicalEvents = :te, rawDataS3Keys = list_append(if_not_exists(rawDataS3Keys, :empty), :keys), collected_at = :ca",
        ExpressionAttributeValues={
            ":td": technical_data,
            ":vd": _sanitize_decimal(valuation_data),
            ":te": events if events else None,
            ":keys": [s3_key],
            ":empty": [],
            ":ca": datetime.utcnow().isoformat() + "Z",
        },
    )

    return {
        "symbol": symbol,
        "date": today,
        "technicalData": {k: float(v) if isinstance(v, Decimal) else v for k, v in technical_data.items()},
        "valuationData": valuation_data,
        "s3Key": s3_key,
    }


def _collect_valuation_data(ticker):
    """Extract valuation fundamentals from yfinance ticker.info."""
    try:
        info = ticker.info
    except Exception:
        return {}
    fields = {
        "trailingPE": "trailingPE",
        "forwardPE": "forwardPE",
        "priceToBook": "priceToBook",
        "marketCap": "marketCap",
        "enterpriseValue": "enterpriseValue",
        "enterpriseToEbitda": "enterpriseToEbitda",
        "revenueGrowth": "revenueGrowth",
        "earningsGrowth": "earningsGrowth",
        "profitMargins": "profitMargins",
        "operatingMargins": "operatingMargins",
        "returnOnEquity": "returnOnEquity",
        "debtToEquity": "debtToEquity",
        "totalRevenue": "totalRevenue",
        "ebitda": "ebitda",
        "freeCashflow": "freeCashflow",
    }
    result = {}
    for key, info_key in fields.items():
        val = info.get(info_key)
        if val is not None:
            result[key] = val
    return result


def _sanitize_decimal(obj):
    """Convert floats to Decimal for DynamoDB."""
    if isinstance(obj, float):
        return Decimal(str(round(obj, 6)))
    if isinstance(obj, dict):
        return {k: _sanitize_decimal(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_decimal(i) for i in obj]
    return obj


STALENESS_THRESHOLD_HOURS = 2


def _check_staleness(symbol, today):
    """Return True if data was collected within the staleness threshold."""
    try:
        resp = table.get_item(
            Key={"PK": f"STOCK#{symbol}", "SK": f"DATE#{today}"},
            ProjectionExpression="collected_at",
        )
        collected_at = resp.get("Item", {}).get("collected_at")
        if not collected_at:
            return False
        collected_time = datetime.fromisoformat(collected_at.replace("Z", "+00:00"))
        age_hours = (datetime.now(collected_time.tzinfo) - collected_time).total_seconds() / 3600
        return age_hours < STALENESS_THRESHOLD_HOURS
    except Exception:
        return False


def _compute_rsi(close, period=14):
    """Compute RSI-14 from a pandas Series of closing prices."""
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    avg_gain = gain.rolling(window=period).mean().iloc[-1]
    avg_loss = loss.rolling(window=period).mean().iloc[-1]

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(float(100 - (100 / (1 + rs))), 2)


def _count_consecutive_days_below(close, dma_series):
    """Count consecutive recent trading days where price closed below 200 DMA."""
    count = 0
    for i in range(len(close) - 1, -1, -1):
        if close.iloc[i] < dma_series.iloc[i]:
            count += 1
        else:
            break
    return count


def _classify_stage(close, dma_series):
    """Classify stock into Stage 1/2/3/4 based on price vs 200 DMA slope."""
    if len(dma_series) < 20:
        return "unknown"

    price = float(close.iloc[-1])
    dma_now = float(dma_series.iloc[-1])
    dma_20d_ago = float(dma_series.iloc[-20])
    dma_slope = dma_now - dma_20d_ago
    above = price > dma_now

    if above and dma_slope > 0:
        return "stage_1"  # uptrend — price above rising DMA
    if above and dma_slope <= 0:
        return "stage_2"  # topping — price above but DMA flattening/falling
    if not above and dma_slope < 0:
        return "stage_3"  # downtrend — price below falling DMA
    # not above and dma_slope >= 0
    return "stage_4"  # bottoming — price below but DMA flattening/rising


def _swing_levels(close, window=20):
    """Find multiple support and resistance levels with volume context."""
    if len(close) < window * 2:
        return None, None, None, None
    price = float(close.iloc[-1])

    # Use longer history for more levels
    lookback = min(len(close), window * 10)
    recent = close.tail(lookback)
    vals = recent.values

    lows = []
    highs = []
    for i in range(window, len(vals) - window):
        local_min = min(vals[i - window:i + window + 1])
        local_max = max(vals[i - window:i + window + 1])
        if vals[i] == local_min:
            lows.append(float(vals[i]))
        if vals[i] == local_max:
            highs.append(float(vals[i]))

    # Deduplicate nearby levels (within 2% of each other)
    def dedup(levels, pct=0.02):
        if not levels:
            return []
        levels = sorted(set(levels))
        result = [levels[0]]
        for l in levels[1:]:
            if abs(l - result[-1]) / result[-1] > pct:
                result.append(l)
        return result

    supports = dedup(sorted([l for l in lows if l < price], reverse=True))[:3]
    resistances = dedup(sorted([h for h in highs if h > price]))[:3]

    return (
        supports[0] if supports else None,
        resistances[0] if resistances else None,
        supports,
        resistances,
    )



def _volume_at_support_break(close, volume, support_level):
    """Check if support was recently broken and with what volume."""
    if support_level is None or len(close) < 5:
        return None
    vals = close.values
    vols = volume.values
    avg_vol = float(volume.tail(30).mean())
    # Look back 10 days for a support break
    for i in range(len(vals) - 1, max(len(vals) - 11, 0), -1):
        if i > 0 and vals[i - 1] > support_level and vals[i] < support_level:
            vol_ratio = float(vols[i]) / avg_vol if avg_vol > 0 else 1
            if vol_ratio > 1.5:
                return "broken_high_volume"
            elif vol_ratio > 1.0:
                return "broken_moderate_volume"
            else:
                return "broken_low_volume"
    return None

def _compute_atr(hist, period=14):
    """Compute Average True Range."""
    if len(hist) < period + 1:
        return None
    h = hist["High"].values
    l = hist["Low"].values
    c = hist["Close"].values
    tr = []
    for i in range(1, len(h)):
        tr.append(max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])))
    if len(tr) < period:
        return None
    return float(sum(tr[-period:]) / period)


def _relative_strength_vs_nifty(close):
    """Compare stock's 3-month return vs Nifty 50."""
    try:
        nifty = yf.Ticker("^NSEI").history(period="3mo")["Close"]
        if nifty.empty or len(close) < 63:
            return "unknown"
        stock_ret = (float(close.iloc[-1]) / float(close.iloc[-63]) - 1) * 100
        nifty_ret = (float(nifty.iloc[-1]) / float(nifty.iloc[0]) - 1) * 100
        diff = stock_ret - nifty_ret
        if diff > 5:
            return "outperform"
        if diff < -5:
            return "underperform"
        return "inline"
    except Exception:
        return "unknown"
# deploy Sun Apr  5 16:32:26 IST 2026
# deploy Sun Apr  5 16:35:48 IST 2026
