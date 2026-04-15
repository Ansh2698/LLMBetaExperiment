# Stock Master — Complete System Design & Architecture

> Last updated: 2026-04-09

## 1. Problem Statement

Build a daily AI-powered stock monitoring dashboard for ~30 NSE stocks. The system collects price data, corporate announcements, fundamentals, and earnings call transcripts, runs multi-dimensional AI analysis via AWS Bedrock, maintains persistent context memory across runs, and surfaces actionable alerts through an investor-profile-aware decision framework. The investor can upload their own valuation models (CSV) and company research (HTML/TXT) to personalize the analysis.

---

## 2. High-Level Architecture

```
┌──────────────────────────────────────────────────────────────────────────┐
│                    Frontend (S3 + CloudFront)                            │
│  React + TypeScript + Vite                                               │
│  Dashboard → Alert Cards (EXIT/WATCH/BUY) → Stock Detail Modal           │
│  Includes: Your Model & Research section per stock                       │
└────────────────────────────┬─────────────────────────────────────────────┘
                             │ HTTPS
┌────────────────────────────┴─────────────────────────────────────────────┐
│                    API Gateway (REST)                                     │
│                                                                          │
│  GET  /stocks              → PortfolioFunction (list portfolio)           │
│  POST /stocks              → PortfolioFunction (add stock)                │
│  DELETE /stocks/{symbol}   → PortfolioFunction (remove stock)             │
│  GET  /analysis            → AnalysisResultsFunction (all stocks today)   │
│  GET  /analysis/{symbol}   → AnalysisResultsFunction (single + history)   │
│  POST /analyze             → StartAnalyzeFunction (trigger pipeline)      │
│  POST /upload              → UploadFunction (concall PDF upload)          │
│  POST /profile             → ProfileFunction (upload valuation/research)  │
│  GET  /profile/{symbol}    → ProfileFunction (read profile for UI)        │
└────────────────────────────┬─────────────────────────────────────────────┘
                             │
┌────────────────────────────┴─────────────────────────────────────────────┐
│              Step Functions Pipeline (StockMaster-AnalysisPipeline)       │
│                                                                          │
│  Trigger: EventBridge (4:00 PM IST / 10:30 UTC weekdays)                 │
│           OR POST /analyze (manual)                                      │
│           OR concall PDF upload (auto-trigger)                           │
│                                                                          │
│  Step 1: GetPortfolio (OrchestratorFunction)                             │
│       → Reads all stocks from Portfolio DynamoDB table                    │
│       → Returns: { symbols: [...], stock_meta: {...} }                   │
│                                                                          │
│  Step 2: Map (per stock, maxConcurrency=10)                              │
│       ├── Parallel Collectors ──────────────────────────────┐            │
│       │   ├── PriceCollectorFunction (yfinance + screener)  │            │
│       │   ├── AnnouncementCollectorFunction (screener.in)   │            │
│       │   ├── ConcallCollectorFunction (screener → BSE)     │            │
│       │   └── FundamentalsCollectorFunction (screener.in)   │            │
│       │                                                     │            │
│       └── AnalyzerFunction (Bedrock) ◄──────────────────────┘            │
│            ├── Load collected data from DynamoDB                          │
│            ├── Load context memory (DynamoDB Context table)               │
│            ├── Load investor profile (S3)                                 │
│            ├── Load company profile — valuation + research (S3)           │
│            ├── Run 4 analysis prompts (Bedrock)                           │
│            ├── Run synthesizer prompt (Bedrock)                           │
│            ├── Enrich with valuation confidence                           │
│            ├── Store results (DynamoDB AnalysisResults table)             │
│            └── Update context memory (DynamoDB Context table)             │
└──────────────────────────────────────────────────────────────────────────┘
```

---

## 3. AWS Infrastructure (CDK — StockMasterStack)

Region: `us-east-1` (fallback from `ap-south-1` via `CDK_DEFAULT_REGION`)
Account: `680135733316`

### 3.1 DynamoDB Tables

| Table | Partition Key | Sort Key | Purpose |
|-------|-------------|----------|---------|
| StockMaster-Portfolio | PK (USER#default) | SK (STOCK#{symbol}) | Portfolio stocks with metadata |
| StockMaster-AnalysisResults | PK (STOCK#{symbol}) | SK (DATE#{yyyy-mm-dd}) | Daily analysis results per stock |
| StockMaster-ConcallHistory | PK (STOCK#{symbol}) | SK (CONCALL#{date}) | Concall transcripts and metadata |
| StockMaster-Context | PK (STOCK#{symbol} or SECTOR#{name}) | SK (CONTEXT#stock or CONTEXT#sector) | Persistent context memory across runs |

All tables: PAY_PER_REQUEST billing, DESTROY removal policy.

### 3.2 S3 Buckets

| Bucket | Purpose | Key Prefixes |
|--------|---------|-------------|
| DataBucket | All data storage | `prompts/` — prompt templates and config |
| | | `profiles/{SYMBOL}.json` — investor valuation + research profiles |
| | | `concalls/{SYMBOL}/` — uploaded and scraped concall PDFs/text |
| | | `collected/{SYMBOL}/` — raw collected data snapshots |
| FrontendBucket | Static website hosting | Vite build output, served via CloudFront |

### 3.3 Lambda Functions

| Function | Runtime | Timeout | Memory | Purpose |
|----------|---------|---------|--------|---------|
| PortfolioFunction | Python 3.11 | 10s | 128MB | CRUD for portfolio stocks |
| PriceCollectorFunction | Python 3.11 | 5min | 512MB | Collects price, technical indicators, quarterly results via yfinance + screener |
| AnnouncementCollectorFunction | Python 3.11 | 5min | 256MB | Scrapes corporate announcements from screener.in |
| ConcallCollectorFunction | Python 3.11 | 5min | 256MB | Scrapes concall transcripts from screener.in → BSE |
| FundamentalsCollectorFunction | Python 3.11 | 5min | 256MB | Collects fundamental data from screener.in |
| UploadFunction | Python 3.11 | 30s | 256MB | Handles concall PDF upload, Textract extraction, auto-triggers pipeline |
| AnalyzerFunction | Python 3.11 | 10min | 512MB | Core AI analysis engine — runs all prompts via Bedrock |
| AnalysisResultsFunction | Python 3.11 | 30s | 128MB | API for reading analysis results |
| OrchestratorFunction | Python 3.11 | 10s | 128MB | Reads portfolio for Step Functions pipeline |
| StartAnalyzeFunction | Python 3.11 | 10s | 128MB | Starts Step Functions execution from API |
| ProfileFunction | Python 3.11 | 2min | 256MB | Handles valuation CSV + research doc upload/read, triggers single-stock reanalysis |

### 3.4 Other Resources

- **CloudFront Distribution**: Serves frontend with HTTPS, SPA routing (404 → index.html)
- **API Gateway**: REST API with CORS (all origins, all methods)
- **Step Functions**: `StockMaster-AnalysisPipeline` with 30min timeout
- **EventBridge Rule**: Cron `30 10 ? * MON-FRI *` (4:00 PM IST weekdays)
- **Lambda Layer (CommonLayer)**: Shared DynamoDB helpers, API response formatters, NSE symbols

### 3.5 IAM Permissions

- AnalyzerFunction: `bedrock:InvokeModel` (all resources)
- ProfileFunction: `bedrock:InvokeModel` (all resources) + invoke AnalyzerFunction
- UploadFunction: `textract:DetectDocumentText` + start Step Functions execution
- StartAnalyzeFunction: start Step Functions execution
- All functions: appropriate DynamoDB read/write grants per table
- All collector functions: S3 read/write on DataBucket


---

## 4. AI Analysis Engine — Prompt Architecture

### 4.1 Prompt Configuration (`prompts/_config.json`)

```json
{
  "version": "2.0",
  "active_prompts": ["technical_analysis", "announcement_check", "concall_comparison", "policy_impact"],
  "synthesizer": "synthesizer",
  "default_model": "us.anthropic.claude-3-7-sonnet-20250219-v1:0",
  "prompt_overrides": {
    "technical_analysis": { "model": "us.anthropic.claude-3-5-haiku-20241022-v1:0" },
    "announcement_check": { "model": "us.anthropic.claude-3-5-haiku-20241022-v1:0" }
  },
  "context_extraction_model": "us.anthropic.claude-3-5-haiku-20241022-v1:0"
}
```

**Design Decision**: Haiku for technical_analysis and announcement_check (cheaper, faster — these are data-heavy but reasoning-light). Sonnet for concall_comparison, policy_impact, and synthesizer (require deeper reasoning and cross-referencing).

### 4.2 Prompt Pipeline Flow

```
Collected Data (DynamoDB)
    │
    ├── investor_profile (S3: prompts/investor-profile.md)
    ├── company_profile (S3: profiles/{SYMBOL}.json) — valuation + research
    ├── accumulated_context (DynamoDB: Context table)
    ├── valuation_data (from collectors — market PE, margins, etc.)
    ├── technical_data (price, DMA, RSI, volume)
    ├── announcements (scraped corporate announcements)
    ├── concall transcripts (latest + previous quarter)
    │
    ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 1: Run 4 Individual Analysis Prompts (in sequence)        │
│                                                                 │
│  1. technical_analysis  → Price/volume/indicator analysis        │
│  2. announcement_check  → Corporate announcement evaluation      │
│  3. concall_comparison  → Earnings call deep analysis            │
│  4. policy_impact       → Macro/regulatory impact assessment     │
│                                                                 │
│  Each returns: { alert_level, summary, details, ... }           │
│  Prompts may be SKIPPED if data is insufficient                 │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 2: Synthesizer Prompt                                     │
│                                                                 │
│  Inputs: all 4 prompt results + investor profile +              │
│          company profile + data completeness + skipped prompts   │
│                                                                 │
│  Outputs: final verdict, trade decision, signal scores,          │
│           valuation view, key risk/catalyst, watch items          │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 3: Valuation Confidence Enrichment                        │
│                                                                 │
│  Post-processes synthesizer output to add confidence scoring     │
│  based on data completeness and signal alignment                 │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│  STEP 4: Context Memory Update                                  │
│                                                                 │
│  Extracts key facts from this run and stores in Context table    │
│  for use in future analysis runs (trend tracking)                │
└─────────────────────────────────────────────────────────────────┘
```

### 4.3 Prompt Details — What Each Prompt Receives

| Prompt | Model | investor_profile | company_profile | accumulated_context | valuation_data | Purpose |
|--------|-------|:---:|:---:|:---:|:---:|---------|
| **technical_analysis** | Haiku | ✗ | ✗ | ✗ | ✗ | Pure price/volume/indicator analysis. Intentionally isolated from fundamental data to avoid bias. Receives: price history, DMA, RSI, volume, quarterly results. |
| **announcement_check** | Haiku | ✓ | ✗ | ✓ | ✓ | Evaluates corporate announcements for materiality. Uses investor profile to frame alert levels. No company_profile — announcements should be evaluated on their own merit. |
| **concall_comparison** | Sonnet | ✓ | ✓ | ✓ | ✓ | Deep analysis of latest vs previous earnings call. Cross-references management commentary against investor's valuation assumptions. Flags where guidance confirms/contradicts investor's projections. |
| **policy_impact** | Sonnet | ✓ | ✗ | ✓ | ✓ | Macro/regulatory impact assessment. No company_profile — policy analysis is sector-level, not thesis-level. |
| **synthesizer** | Sonnet | ✓ | ✓ | ✓ | ✓ | Final verdict combining all prompt results. Compares AI fair value against investor's valuation model. Produces trade decision, signal scores, confidence. |

**Design Decision — Why company_profile is only in synthesizer + concall_comparison:**
- Technical analysis must remain pure price/volume — adding valuation assumptions would contaminate technical signals
- Announcement check evaluates events on materiality, not against a thesis
- Policy impact is macro-level, not stock-thesis-level
- Concall comparison benefits from knowing investor's assumptions to flag divergences
- Synthesizer is where "does this stock match my thesis?" belongs — it cross-references everything

### 4.4 Prompt Skip Logic

Prompts are skipped when required data is missing:
- `concall_comparison`: Skipped if no concall transcript available (< 500 chars)
- `announcement_check`: Skipped if no announcements collected
- Other prompts: Always run (they have fallback handling for missing data)

Skipped prompts are recorded in `skippedPrompts` field and passed to the synthesizer so it can adjust confidence accordingly.

### 4.5 Synthesizer Output Schema

```json
{
  "overall_alert_level": "green | yellow | red",
  "decision": "BUY | HOLD | EXIT",
  "alert_reasoning": "Why this alert level",
  "valuation_view": "Fair value assessment referencing investor's model",
  "valuation_analysis": {
    "method": "PE | DCF | ...",
    "fair_value_per_share": "₹X",
    "current_price": "₹X",
    "upside_downside": "+X%",
    "verdict": "undervalued | fairly_valued | overvalued"
  },
  "trade_decision": {
    "action": "BUY | HOLD | EXIT",
    "entry_price": "₹X",
    "stop_loss": "₹X",
    "target_price": "₹X",
    "risk_reward": "1:X",
    "position_sizing": "full | half | quarter",
    "confirmation_needed": "..."
  },
  "signal_scores": {
    "technical": { "score": 0.7, "weight": 0.25, "reasoning": "..." },
    "announcements": { "score": 0.5, "weight": 0.2, "reasoning": "..." },
    "concall": { "score": 0.8, "weight": 0.35, "reasoning": "..." },
    "valuation": { "score": -0.2, "weight": 0.1, "reasoning": "..." },
    "policy": { "score": 0.6, "weight": 0.1, "reasoning": "..." }
  },
  "confidence": 0.85,
  "final_score": 0.61,
  "signal_conflicts": "Description of conflicting signals",
  "stage_assessment": "Stage 1/2/3/4 assessment",
  "key_catalyst": "Primary growth catalyst",
  "key_risk": "Primary risk factor",
  "watch_items": ["Items to monitor"],
  "data_quality_note": "Notes on data completeness"
}
```


---

## 5. Context Memory System

### 5.1 Purpose

The context memory system maintains persistent intelligence across analysis runs. Without it, each daily analysis would be stateless — unable to track trends, detect deterioration, or compare against historical patterns.

### 5.2 Architecture

Stored in `StockMaster-Context` DynamoDB table with two types:

**Stock Context** (`PK: STOCK#{symbol}, SK: CONTEXT#latest` + daily snapshot `SK: CONTEXT#{date}`):

Quantitative fields (computed from actual data, NO AI):
- `alert_history`: Last 8 alert levels — tracks trend (improving/deteriorating)
- `valuation_snapshots`: Last 6 snapshots with PE, forward PE, EV/EBITDA, P/B, market cap
- `quarterly_metrics`: Last 6 quarters with revenue growth, EBITDA margin, PAT growth
- `technical_patterns`: Current stage, RSI, days below DMA, relative strength
- `price_levels`: Historical support/resistance levels (last 3 each)

Qualitative fields (AI-extracted via Haiku):
- `management_tone_history`: Last 6 tones (bullish/cautious/bearish)
- `guidance_tracking`: One-line trend string (e.g., "Revenue: 25% → 21% → 15%")
- `earnings_trajectory`: accelerating/stable/decelerating/declining
- `key_facts`: Structured facts with expiry (see §5.4)
- `unresolved_red_flags`: Max 5 active flags (resolved ones removed each run)
- `resolved_items`: Last 5 resolved flags (for tracking resolution)
- `investor_watch_items`: 3-5 items to monitor next run

**Sector Context** (`PK: SECTOR#{name}, SK: CONTEXT#latest` + daily snapshot):
- `sector_health`: One-line assessment
- `common_tailwinds`: Positive factors shared across stocks
- `common_headwinds`: Negative factors shared across stocks
- `divergent_stocks`: Stocks diverging from sector trend
- `sector_trend`: improving/stable/deteriorating
- `alert_distribution`: `{ green: N, yellow: N, red: N }`
- `contributing_stocks`: Which stocks were analyzed in this rollup
- `last_updated`: Date

### 5.3 Context Flow

```
Previous Run Results → context_manager.update_stock_context()
    ├── Quantitative: computed directly from stock_data (no AI)
    │   ├── Append alert to alert_history (cap 8)
    │   ├── Append valuation snapshot (cap 6, dedupe by date)
    │   ├── Append quarterly metrics (cap 6, dedupe by quarter)
    │   └── Update technical patterns and price levels
    │
    └── Qualitative: extracted via Haiku
        ├── Tone, guidance tracking, earnings trajectory
        ├── key_facts with { category, text, date, ttl_days, confidence }
        ├── Red flags (merge, dedupe, cap 5)
        └── Resolved items tracking

Next Run → context_manager.build_context_injection(symbol, sector)
    ├── Load stock context + sector context from DynamoDB
    ├── Build quarterly trend comparison table
    ├── Build valuation history
    ├── Include alert + tone trends
    ├── Filter key_facts by TTL (expire old ones)
    ├── Group active facts by category (catalyst/risk/guidance/event/strategic)
    ├── Include red flags and watch items
    ├── Append sector context
    └── Cap total injection at 3500 chars
```

### 5.4 Structured Key Facts Schema

Each extracted fact follows this schema:
```json
{
  "category": "risk | catalyst | guidance | event | strategic_shift",
  "text": "Concise fact description",
  "date": "2026-04-09",
  "ttl_days": 90,
  "confidence": 0.8
}
```

**TTL guidelines** (set by AI during extraction):
- `30 days`: Short-term events (quarterly results, one-time orders)
- `90 days`: Guidance changes, catalysts, recurring risks
- `180 days`: Strategic shifts (M&A, new segments, major capex)

**Expiry logic**: Facts are filtered at both storage time (`update_stock_context`) and injection time (`build_context_injection`). A fact is expired when `today - fact.date > ttl_days`.

**Cap**: Max 20 active facts per stock, prioritized by recency then confidence.

**Injection format** (grouped by category with age):
```
KEY INTELLIGENCE:
  🚀 Catalysts:
    - 9x Sangli capacity expansion on track for Q2 FY27 (15d ago)
    - Hyosung GIS partnership signed (45d ago)
  📊 Guidance:
    - FY26 revenue narrowed to 700-800cr (30d ago)
  ⚠ Risks:
    - Turkey concentration at 55.9% of H1 revenue (60d ago)
```

### 5.5 Sector Context Rollup

**Trigger**: Called after all stocks in a sector are analyzed in a pipeline run.

**Aggregation logic**:
1. Collect alert levels from all stocks → compute distribution (e.g., 5 green, 2 yellow, 1 red)
2. Sector health derived from distribution (>50% green = healthy)
3. AI identifies common themes across stock summaries
4. Tracks which stocks contributed and when
5. Identifies divergent stocks (e.g., one stock red while sector is green)

**Stored fields**: `sector_health`, `common_tailwinds`, `common_headwinds`, `divergent_stocks`, `sector_trend`, `alert_distribution`, `contributing_stocks`, `last_updated`

### 5.6 Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Quantitative fields: no AI** | Financial numbers must come from actual data sources (yfinance, screener.in), not AI extraction. Prevents hallucinated metrics in context. |
| **Qualitative fields: Haiku only** | Cheap model sufficient for extracting tone/themes. Sonnet reserved for analysis prompts. |
| **TTL-based expiry** | Old context (e.g., guidance from 6 months ago that's been superseded) decays automatically. Prevents stale insights from biasing current analysis. |
| **Structured facts vs freeform text** | Fixed schema (category/text/date/ttl/confidence) ensures consistency across runs. Freeform text degrades over time as different AI runs produce different formats. |
| **Daily snapshots** | Both `CONTEXT#latest` (for fast reads) and `CONTEXT#{date}` (for history) are stored. Enables debugging and rollback if context gets corrupted. |
| **3500 char injection cap** | Prevents context from consuming too many prompt tokens. Forces prioritization of recent, high-confidence facts. |
| **Sector context tracks contributing stocks** | Ensures transparency about which stocks informed the sector view. Prevents stale sector context when portfolio changes. |

---

## 6. Investor Profile System

### 6.1 Investor Profile (`prompts/investor-profile.md`)

A static markdown file stored in S3 that defines the investor's:
- Investment philosophy and style
- Risk tolerance and position sizing rules
- Alert level rules (what triggers EXIT/WATCH/BUY)
- Sector preferences and biases

Injected into: `announcement_check`, `concall_comparison`, `policy_impact`, `synthesizer`

**Design Decision**: Not injected into `technical_analysis` because technical signals should be objective, not influenced by investor philosophy.

### 6.2 Company Profile (`profiles/{SYMBOL}.json`)

Per-stock profile uploaded by the investor containing two types of data:

#### Valuation Sheet (CSV upload)
Parsed by `parse_valuation_csv()` — NO AI for numbers, deterministic parsing:
- Financial projections: Sales, OPM, Operating Profit, Interest, Depreciation, PBT, Tax%, Net Profit, PE, Market Cap, Share Price, PAT Growth (multi-year)
- Buying price table: Price targets at various CAGR levels (e.g., ₹1001 at 12%, ₹925 at 15%)
- Management guidance: FY26 and long-term targets
- Notes: Capex plans, acquisitions, tracking items, tax notes, key assumptions

**CSV Parser Design Decisions**:
- Tries tab-delimited first, falls back to comma if max columns ≤ 1
- Year headers detected from first row matching `20\d{2}` pattern
- Side-table detection: "Buying Price" column header detected and price/CAGR pairs extracted from adjacent columns
- AI used ONLY for free-text notes structuring (via Haiku) — never for financial numbers

#### Research Document (HTML/TXT/MD upload)
Parsed by `extract_research_profile()` using Sonnet:
- Business overview, founding, headquarters
- Revenue segments with growth driver flags
- Growth triggers and competitive advantages
- Management track record
- Investment thesis
- Historical concall insights

**HTML Stripping** (`_strip_html()`):
- Extracts `<body>` content only (handles Google Docs exported HTML)
- Removes `<script>`, `<style>`, `<template>` blocks via regex
- Converts block tags to newlines, table cells to tabs
- Strips remaining tags, decodes HTML entities
- Produces clean structured text for AI extraction

### 6.3 Profile Upload Flow

```
User uploads file in Stock Modal
    │
    ▼
Frontend (UploadProfile component)
    ├── Valuation CSV: reads as text, sends to POST /profile { symbol, type: "valuation", content }
    └── Research Doc: reads as text (.html/.txt/.md), sends to POST /profile { symbol, type: "research", content }
    │
    ▼
ProfileFunction Lambda
    ├── Content hash check (MD5 of symbol:type:content)
    │   └── If hash matches existing profile._last_hash → skip (no reparse, no reanalysis)
    │
    ├── Valuation: parse_valuation_csv() → deterministic number extraction
    │   └── AI only for free-text notes via _extract_notes_with_ai() (Haiku)
    │
    ├── Research: _strip_html() → extract_research_profile() (Sonnet)
    │
    ├── Merge with existing profile (valuation keys replace, research keys replace)
    │
    ├── Save to S3: profiles/{SYMBOL}.json
    │
    └── Trigger single-stock reanalysis
        └── Async Lambda invoke of AnalyzerFunction with { symbols: [SYMBOL] }
        └── InvocationType: "Event" — non-blocking, upload response returns immediately
```

**Design Decision — Single-stock reanalysis vs full pipeline**:
- Profile upload triggers AnalyzerFunction directly (not Step Functions)
- This skips data collection (uses existing collected data from DynamoDB)
- Only re-runs the AI analysis prompts + synthesizer (~20 seconds vs ~4 minutes)
- The newly uploaded profile is picked up because analyzer reads profiles from S3 at runtime

**Design Decision — Duplicate upload protection**:
- MD5 hash of `symbol:type:raw_content` stored as `_last_hash` in profile
- If same content uploaded again → returns immediately, no parsing, no AI calls, no reanalysis
- Saves Bedrock token costs on accidental re-uploads

### 6.4 How Company Profile Gets Injected

The `_format_company_profile()` function in the analyzer formats the profile into a compact text block (max 3000 chars):

```
INVESTOR'S VALUATION MODEL:
  Sales: 2022:183 | 2023:253 | ... | 2029:2083
  Net Profit: 2022:38 | ... | 2029:343
  Opm: 2022:13% | ... | 2029:23%
  Pe: 2025:100x | 2026:50x | ... | 2029:45x
  Share Price: 2026:973 | ... | 2029:1996
  Buying prices: ₹1001 at 12%, ₹925 at 15%, ...
  FY26 Guidance: { topline: 700-800cr, OPM: 17-18% }
  Long-term Guidance: { topline: 2000cr, OPM: 17-18% }
  Capex: Sangli Global Coil Factory; Capacity expansion 9x
  Acquisitions: Mehru 120cr March 2025; Cochin

BUSINESS: Quality Power Electrical Equipments Ltd...
SEGMENTS: Power Products | Power Quality Equipment
GROWTH TRIGGERS: 9x Sangli expansion; CPC backward integration; ...
INVESTOR THESIS: Structural demand + capacity expansion + mix upgrade
MOAT: Global HVDC/FACTS manufacturer; 80%+ exports; ...
MGMT TRACK RECORD: ...
```

---

## 7. Data Collection Layer

### 7.1 Collection Architecture

All collectors follow the same pattern:
```python
def handler(event, context):
    for symbol in event["symbols"]:
        try:
            results[symbol] = collect(symbol)
        except Exception as e:
            results[symbol] = {"error": str(e)}
    return results
```

Each collector runs as a separate Lambda within the Step Functions Parallel state. Retries are handled at two levels:
- **Lambda level**: Each collector has `addRetry({ maxAttempts: 2, backoffRate: 2 })` in Step Functions
- **Per-stock level**: Individual stock failures within a collector are caught and returned as `{"error": "..."}` without failing the Lambda

### 7.2 Staleness Check & Cache Policy

The price collector implements a staleness check to avoid redundant collection:
```python
STALENESS_THRESHOLD_HOURS = 2

def _check_staleness(symbol, today):
    # Read collected_at from DynamoDB
    # If collected within 2 hours → skip re-collection, return cached
    # Otherwise → proceed with fresh collection
```

Every DynamoDB write includes `collected_at` (ISO timestamp). If a manual re-analyze is triggered at 4:05 PM after the 4:00 PM daily run, the collectors will skip re-collection and reuse the existing data.

### 7.3 Per-Stock Error Isolation

The Step Functions pipeline uses `addCatch` on both the parallel collectors and the analyzer:
```
parallelCollectors.addCatch(stockFailed)  → catches collector failures
analyzeStock.addCatch(stockFailed)        → catches analyzer failures
```

If QPOWER's collector fails, the pipeline continues processing all other stocks. The failed stock gets a Pass state recording the error, and the Map continues.

### 7.4 Pipeline Timeout

Pipeline timeout: **45 minutes** (increased from 30). With 18 stocks at maxConcurrency=10, each stock taking ~2 min for collection + ~20 sec for analysis, typical runtime is ~8-10 minutes. The 45-minute buffer handles retries, slow API responses, and Bedrock throttling.

### 7.5 Price Collector (`price_collector.py`)
- Source: yfinance (`{SYMBOL}.NS`) + screener.in for quarterly results
- Staleness check: skips if data collected within 2 hours
- Collects: Current price, 200 DMA, 50 DMA, RSI, volume (today + 30d avg), quarterly results, 52w high/low
- Calculates: Days below DMA, stage assessment (Stage 1-4), volume ratio, technical events
- Stores: DynamoDB AnalysisResults table (with `collected_at`) + S3 raw data
- Fallback: If yfinance returns empty data → raises ValueError, caught by Step Functions retry

### 7.6 Announcement Collector (`announcement_collector.py`)
- Source: screener.in corporate announcements page
- Collects: Recent corporate announcements with dates and descriptions
- Stores: DynamoDB AnalysisResults table
- Fallback: If screener.in is down → returns empty announcements, analyzer skips announcement_check prompt

### 7.7 Concall Collector (`concall_collector.py`)
- Source: screener.in → BSE filings
- Collects: Latest and previous quarter earnings call transcripts
- **Explicit fallback**: If scrape fails but cached concalls exist in DynamoDB → uses cached data, flags `source: "cached"` and updates data completeness with "Using cached concalls (scrape failed)"
- Stores: DynamoDB ConcallHistory table + S3 text files
- Minimum transcript length: 500 chars (below this, treated as no concall)

### 7.8 Fundamentals Collector (`fundamentals_collector.py`)
- Source: screener.in
- Collects: PE, EV/EBITDA, revenue growth, earnings growth, profit margins, ROE, D/E, market cap
- Stores: DynamoDB AnalysisResults table as `valuationData` and `fundamentalsData`

### 7.9 Concall Upload (`upload/handler.py`)
- Accepts: Base64-encoded PDF via POST /upload
- Processing: Stores PDF in S3, extracts text via AWS Textract
- Storage: Text in S3, metadata in ConcallHistory DynamoDB
- Auto-trigger: Starts full Step Functions pipeline after upload (all stocks)

---

## 8. Frontend Architecture

### 8.1 Tech Stack
- React 18 + TypeScript + Vite
- CSS Modules for component-scoped styling
- No state management library — useState + useEffect + props

### 8.2 Components

| Component | Purpose |
|-----------|---------|
| **App.tsx** | Router — single page with AlertsPage |
| **AlertsPage.tsx** | Main dashboard — fetches analysis, renders alert cards + filters |
| **DashboardLayout.tsx** | Layout wrapper with header |
| **AlertCard.tsx** | Stock card showing alert level, summary, key metrics |
| **StockDetail.tsx** | Full stock modal with all analysis sections |
| **FilterBar.tsx** | Filter by alert level (EXIT/WATCH/BUY) |
| **StockSearch.tsx** | NSE symbol search + add to portfolio |
| **PortfolioList.tsx** | List of portfolio stocks |
| **ReanalyzeButton.tsx** | Triggers full pipeline (POST /analyze) |
| **UploadConcall.tsx** | Drag-and-drop PDF upload for concall transcripts |
| **UploadProfile.tsx** | Valuation CSV / Research Doc upload with type selector |
| **PipelineStatus.tsx** | Pipeline execution status indicator |

### 8.3 Stock Detail Modal Sections

The modal (`StockDetail.tsx`) renders these sections in order:

1. **Header**: Symbol, alert badge (EXIT/WATCH/ACCUMULATE), confidence %
2. **Data Completeness Bar**: ✓/✗ for Price, Announcements, Concall, Valuation
3. **Verdict**: Alert icon, decision, score, recommendation text, reasoning
4. **Trade Setup** (collapsible, default open): Entry, stop loss, target, risk:reward, position sizing
5. **Signal Scores** (collapsible): Per-prompt scores with bar visualization
6. **Investment Thesis** (collapsible, default open): AI-generated summary
7. **Signal Conflicts**: Highlighted box if signals disagree
8. **Key Signals**: Stage, valuation view, catalyst, risk
9. **Technical & Valuation** (collapsible): Price grid + valuation metrics
10. **Per-Prompt Analysis** (collapsible each):
    - 🎙 Concall Analysis
    - 📢 Announcements
    - 📊 Technical Analysis
    - 🏛 Policy & Macro
11. **Watch Next** (collapsible): Items to monitor
12. **Data Quality Note**: AI's assessment of data completeness
13. **📋 Your Model & Research** (collapsible, default open): Investor's uploaded data
    - Profile completeness indicators (✓ Valuation Sheet, ✓ Research Doc)
    - Investment thesis (green highlighted box)
    - Valuation projections table (Sales, OPM%, Net Profit, PE, Share Price, PAT Growth)
    - Buying prices by CAGR (styled cards, sorted highest to lowest)
    - Business overview
    - Revenue segments with notes
    - 🚀 Growth triggers
    - 🏰 Competitive advantages
    - Management guidance (2-column card grid: short-term / long-term)
    - 👁 Tracking items
14. **Actions**: Re-analyze button, Upload Concall, Upload Profile

### 8.4 API Client (`api/client.ts`)

| Function | Method | Endpoint | Purpose |
|----------|--------|----------|---------|
| `listStocks()` | GET | /stocks | List portfolio |
| `addStock(symbol)` | POST | /stocks | Add stock |
| `removeStock(symbol)` | DELETE | /stocks/{symbol} | Remove stock |
| `listAnalysis(date?)` | GET | /analysis | All stocks for date |
| `getAnalysis(symbol)` | GET | /analysis/{symbol} | Single stock latest |
| `getAnalysisHistory(symbol, days)` | GET | /analysis/{symbol}?history=true | Historical analysis |
| `triggerAnalysis()` | POST | /analyze | Start full pipeline |
| `uploadConcall(symbol, quarter, file)` | POST | /upload | Upload concall PDF |
| `uploadProfile(symbol, type, content)` | POST | /profile | Upload valuation/research |
| `getProfile(symbol)` | GET | /profile/{symbol} | Read profile for UI display |

Local storage fallback: When `VITE_API_URL` is not set, portfolio operations use localStorage for offline/dev mode.

---

## 9. Trigger & Reanalysis Architecture

### 9.1 Trigger Types

| Trigger | What Runs | Scope | Duration |
|---------|-----------|-------|----------|
| **EventBridge (daily 4 PM IST)** | Full pipeline: collectors + analyzer | All stocks | ~4 min |
| **POST /analyze (Re-analyze All button)** | Full pipeline: collectors + analyzer | All stocks | ~4 min |
| **Concall PDF upload** | Full pipeline: collectors + analyzer | All stocks | ~4 min |
| **Profile upload (valuation/research)** | Analyzer only (no collection) | Single stock | ~20 sec |

### 9.2 Design Decisions

- **Concall upload triggers full pipeline** (not single-stock) because the concall may contain sector-level insights that affect other stocks
- **Profile upload triggers single-stock analyzer only** because valuation/research data is stock-specific and doesn't require fresh market data collection
- **Profile reanalysis is async** (`InvocationType: "Event"`) — upload response returns immediately, analysis runs in background
- **Re-analyze buttons (both per-stock and "Re-analyze All")** trigger the full pipeline — this ensures fresh data collection alongside analysis

---

## 10. Key Design Decisions Log

| Decision | Rationale |
|----------|-----------|
| **Haiku for technical_analysis + announcement_check** | These prompts process structured data (numbers, dates) — cheaper model is sufficient. Sonnet reserved for reasoning-heavy prompts. |
| **company_profile only in synthesizer + concall_comparison** | Technical analysis must stay pure (price/volume only). Announcements evaluated on materiality. Policy is macro-level. Concall benefits from knowing investor assumptions. Synthesizer is where thesis comparison belongs. |
| **investor_profile excluded from technical_analysis** | Technical signals should be objective — investor philosophy shouldn't influence RSI/DMA interpretation. |
| **CSV parsing: no AI for numbers** | Financial numbers must be deterministic. AI used only for free-text notes structuring. Prevents hallucinated numbers in valuation model. |
| **Content hash for duplicate upload detection** | MD5 of raw input content checked before any processing. Saves Bedrock costs on accidental re-uploads. |
| **Single-stock reanalysis for profile uploads** | No need to re-collect market data just because investor uploaded a spreadsheet. Direct Lambda invoke is faster and cheaper than Step Functions. |
| **Context memory via DynamoDB (not S3)** | Low-latency reads needed during analysis. DynamoDB supports atomic updates for concurrent stock processing. |
| **Prompt templates in S3 (not hardcoded)** | Prompts can be updated without redeploying Lambda code. Analyzer reads from S3 at runtime. |
| **Google Docs HTML support** | Investor's research docs are typically in Google Docs. Regex-based HTML stripping handles the complex inline-styled HTML that Google Docs exports. |
| **Buying price side-table detection** | Investor's valuation CSV has a side table (columns 10-11) with buying prices at various CAGR levels. Parser detects "Buying Price" header and extracts price/CAGR pairs from adjacent columns. |

---

## 11. File Structure

```
Stock_Master/
├── infra/
│   ├── bin/app.ts                    # CDK app entry point
│   ├── lib/stock-master-stack.ts     # All infrastructure definition
│   ├── package.json                  # CDK dependencies
│   └── tsconfig.json
├── backend/
│   ├── functions/
│   │   ├── portfolio/handler.py      # Portfolio CRUD
│   │   ├── orchestrator/handler.py   # Reads portfolio for pipeline
│   │   ├── collector/
│   │   │   ├── price_collector.py    # Price + technical data
│   │   │   ├── announcement_collector.py
│   │   │   ├── concall_collector.py
│   │   │   └── fundamentals_collector.py
│   │   ├── analyzer/
│   │   │   ├── handler.py            # Core AI analysis engine
│   │   │   └── context_manager.py    # Persistent context memory
│   │   ├── analysis/handler.py       # Analysis results API
│   │   ├── upload/handler.py         # Concall PDF upload + Textract
│   │   └── profile/handler.py        # Valuation CSV + research doc processing
│   ├── layers/common/                # Shared Lambda layer
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/client.ts             # API client with all endpoints
│   │   ├── components/
│   │   │   ├── StockDetail.tsx        # Full stock modal (main UI)
│   │   │   ├── AlertCard.tsx          # Dashboard stock cards
│   │   │   ├── UploadProfile.tsx      # Valuation/research upload
│   │   │   ├── UploadConcall.tsx      # Concall PDF upload
│   │   │   ├── ReanalyzeButton.tsx    # Pipeline trigger button
│   │   │   └── ...
│   │   ├── pages/AlertsPage.tsx       # Main dashboard page
│   │   └── hooks/usePortfolio.ts      # Portfolio state hook
│   └── package.json
├── prompts/
│   ├── _config.json                   # Prompt configuration
│   ├── technical_analysis.json        # Price/volume analysis prompt
│   ├── announcement_check.json        # Corporate announcements prompt
│   ├── concall_comparison.json        # Earnings call analysis prompt
│   ├── policy_impact.json             # Macro/regulatory prompt
│   ├── synthesizer.json               # Final verdict prompt
│   ├── investor-profile.md            # Investor philosophy and rules
│   └── README.md
├── context/stock-analyst/             # Agent context files
├── agents/stock-analyst.agent-spec.json
├── agent-sops/stock-analysis.sop.md
└── Design_and_Plan.md                 # This file
```

---

## 12. Deployment

```bash
# Build frontend
cd frontend && npm run build

# Deploy everything (infra + frontend + backend)
cd infra && npx cdk deploy --all --require-approval never

# Prompt updates (no deployment needed — read from S3 at runtime)
aws s3 cp prompts/concall_comparison.json s3://BUCKET/prompts/concall_comparison.json
```

CDK deploys: Lambda code, DynamoDB tables, S3 buckets, CloudFront, API Gateway, Step Functions, EventBridge rule, IAM roles, and frontend static assets in a single stack.


---

## 13. Investor Profile (Full Content)

The investor profile is stored at `prompts/investor-profile.md` and injected into announcement_check, concall_comparison, policy_impact, and synthesizer prompts.

```markdown
# Investor Profile

## Investment Style
Technofunda growth investor focused on small-cap companies with strong earnings growth.

## Core Filters
- Revenue growth >20% YoY required
- Profit growth >20% YoY required
- Positive cash flow required
- Avoid pure commodity plays
- Banking: only if ROA and NIM are improving

## Stage-Based Entry/Exit System
- Stage 4 (Bottoming): Price stabilizing after downtrend, 200 DMA flattening → ACCUMULATE
- Stage 1 (Early Uptrend): Price breaking above 200 DMA with volume → BUY / ADD
- Stage 2 (Topping): Price stalling near highs, 200 DMA flattening → AVOID / BOOK PROFITS
- Stage 3 (Downtrend): Price below declining 200 DMA → AVOID / EXIT

Entry: Stage 4 and Stage 1 only. Avoid: Stage 2 and Stage 3.

## Hard Stop-Loss Rule (CRITICAL)
If stock breaks below 200 DMA with strong selling volume AND stays below for 2-3 consecutive
days with no sign of volume buyers returning → EXIT IMMEDIATELY regardless of fundamentals.

## Re-Entry Rules
1. Stock reclaims and stays above 200 DMA for 4-5 consecutive days
2. Volume is sustained
3. Positive cash flow confirmed
4. Fundamentals still intact (growth >20%)

## Valuation Framework
1. Take management's forward guidance
2. Apply base case: reduce guidance by 5% (conservative)
3. Calculate forward EBITDA from base case revenue + margin assumptions
4. Calculate PAT: EBITDA minus depreciation minus interest
5. Assign multiple (EV/EBITDA for capital-intensive, PE for others)
6. Calculate 2-year forward valuation
7. If current price near/above 2-year target → BOOK PROFITS

## Alert Level Mapping
- RED: Below 200 DMA 2-3 days with volume | Growth <20% | Stage 3
- YELLOW: Stage 2 | Growth decelerating toward 20% | 200 DMA being tested
- GREEN: Stage 1 or 4 | Growth >20% | Reasonable valuation
```

---

## 14. Full Prompt Templates

### 14.1 Technical Analysis Prompt

**Model**: Claude 3.5 Haiku | **Context injected**: None (pure technical)

**Template variables**: `{company_name}`, `{stock_symbol}`, `{current_price}`, `{dma_200}`, `{rsi}`, `{volume_today}`, `{volume_avg}`, `{days_below_200dma}`, `{stage}`, `{tech_extras}`

**Analysis framework** (6 steps):
1. **Trend Structure**: Primary/secondary trend, stage classification, DMA slope
2. **Support & Resistance**: S1/S2/S3 levels with distance %, strength, breakdown/breakout scenarios
3. **Volume Confirmation**: Current vs avg, accumulation/distribution signal, support break volume analysis
4. **Bounce vs Breakdown Probability**: Probability estimates with reasoning
5. **Momentum**: RSI reading, divergence detection
6. **Risk Levels**: Stop-loss, downside/upside targets, risk:reward

**Output JSON keys**: `alert_level`, `summary`, `trend` (direction/strength/price_vs_200dma/dma_slope), `support_resistance` (supports/resistances/key_level/breakdown_scenario/breakout_scenario), `volume_analysis`, `bounce_probability`, `momentum`, `technical_signal` (action/outlook/confidence), `risk_levels`, `risk_factors`

**Hard constraint**: Must use ACTUAL support/resistance levels from data, not invented.

**Design Decision**: No investor_profile, no company_profile, no accumulated_context. Technical analysis must be purely objective — price/volume only.

### 14.2 Announcement Check Prompt

**Model**: Claude 3.5 Haiku | **Context injected**: `investor_profile`, `accumulated_context`, `valuation_data`

**Template variables**: `{company_name}`, `{stock_symbol}`, `{sector}`, `{announcements}`, `{valuation_data}`, `{accumulated_context}`, `{investor_profile}`

**Reasoning steps** (enforced order):
1. READ each announcement and classify type
2. EXTRACT numbers (deal sizes, penalties, revenue figures)
3. COMPARE each number against company scale
4. ASSESS cumulative sentiment weighted by materiality
5. Produce assessment

**Analysis framework** (8 sections):
1. **Event Classification**: Order wins, cancellations, regulatory, legal, management, macro, sector policy
2. **Materiality Assessment**: Revenue/margin impact, high/medium/low, one-time vs recurring
3. **Order/Contract Analysis**: Deal size vs company scale, execution risk, revenue visibility
4. **Legal & Regulatory**: Fines, penalties, investigations, escalating vs resolved
5. **Policy & Macro Impact**: Tax, duties, interest rates — tailwind vs headwind
6. **Sentiment & Signal Detection**: Hidden risks, delayed execution, concentration risk
7. **Stock Impact Assessment**: Short-term and medium-term with WHY
8. **Red Flags**: Large low-margin orders, regulatory overhang, concentration risk

**Hard constraints**:
- MUST quantify financial impact where numbers available
- MUST classify each event as material or immaterial
- CANNOT say "mixed sentiment" without explaining which events are positive/negative
- MUST assess order size relative to annual revenue

**Design Decision**: No company_profile — announcements should be evaluated on their own merit, not against investor's thesis.

### 14.3 Concall Comparison Prompt

**Model**: Claude 3.7 Sonnet | **Context injected**: `investor_profile`, `company_profile`, `accumulated_context`, `valuation_data`

**Template variables**: `{company_name}`, `{stock_symbol}`, `{sector}`, `{valuation_data}`, `{latest_concall}`, `{latest_quarter}`, `{previous_concall}`, `{previous_quarter}`, `{accumulated_context}`, `{investor_profile}`, `{company_profile}`

**Reasoning steps** (enforced order):
1. EXTRACT all quantitative data points
2. COMPARE current vs previous quarter — calculate deltas
3. ASSESS management tone citing specific phrases
4. IDENTIFY what management emphasized vs avoided
5. FLAG contradictions between guidance and actual numbers

**Analysis framework** (8 sections):
1. **Guidance Tracking**: Forward-looking statements, upgraded/maintained/downgraded vs previous
2. **Management Tone** (CRITICAL): Bullish/Cautious/Neutral/Concerned/Bearish, tone shifts, linguistic signals
3. **Business Drivers & KPIs**: Operating metrics, what improved/deteriorated/stable
4. **Risk & Threats**: Margin pressure, competition, demand slowdown, execution, balance sheet
5. **Macro & External**: Geopolitical, regulatory, currency, interest rate mentions
6. **Strategic Direction**: Capital allocation changes, expansion plans, new segments
7. **Market Impact Assessment**: Short/medium-term with WHY
8. **Red Flags**: Guidance ambiguity, contradictions, sudden tone change, weak Q&A answers

**Company profile cross-referencing instructions**:
- Flag where management guidance CONFIRMS or CONTRADICTS investor's projections
- Note if management's growth/margin outlook differs from investor's model
- Highlight if buying price thresholds are being approached or exceeded

**Hard constraints**:
- MUST classify guidance as upgraded/maintained/downgraded
- MUST give definitive management tone
- MUST flag if management avoiding key questions
- CANNOT give neutral market impact

**Design Decision**: company_profile included here because knowing investor's assumptions (e.g., "FY26 revenue: 700-800cr, OPM: 17-18%") lets the AI flag when management says something that validates or contradicts the model.

### 14.4 Policy Impact Prompt

**Model**: Claude 3.7 Sonnet | **Context injected**: `investor_profile`, `accumulated_context`, `valuation_data`

**Template variables**: `{company_name}`, `{stock_symbol}`, `{sector}`, `{announcements}`, `{valuation_data}`, `{accumulated_context}`, `{investor_profile}`

**Reasoning steps** (enforced order):
1. IDENTIFY all policy/regulatory events
2. CLASSIFY as company-specific vs sector-wide
3. QUANTIFY impact (% of revenue, cost increase)
4. ASSESS transmission mechanism — how policy reaches the P&L
5. Produce assessment

**Analysis framework** (8 sections):
1. **Policy/Macro Event Identification**: Fiscal, monetary, sector regulation, trade, ESG, industrial, geopolitical
2. **Transmission Mechanism** (CRITICAL): Policy → sector → company flow
3. **Impact Assessment**: Direction (tailwind/headwind), magnitude, time horizon, affected areas
4. **Sector vs Company Impact**: Industry-wide vs company-specific advantage/disadvantage
5. **Second-Order Effects**: Input costs, demand shifts, competitive intensity, supply chain
6. **Policy Trajectory & Uncertainty**: Stable/improving/deteriorating, implementation risk
7. **Stock Impact Assessment**: Short/medium-term with earnings/margins/sentiment linkage
8. **Risks & Opportunities**: Policy-driven growth, regulatory overhangs, cost pressures

**Hard constraints**:
- MUST identify transmission mechanism (policy → sector → company)
- MUST classify as tailwind or headwind
- CANNOT list policies without explaining HOW they affect this company's earnings
- If no material policy events, say so clearly

**Design Decision**: No company_profile — policy analysis is macro/sector-level, not stock-thesis-level.

### 14.5 Synthesizer Prompt

**Model**: Claude 3.7 Sonnet | **Context injected**: ALL (`investor_profile`, `company_profile`, `accumulated_context`, `valuation_data`)

**Template variables**: `{company_name}`, `{stock_symbol}`, `{sector}`, `{all_prompt_results}`, `{skipped_prompts}`, `{data_completeness}`, `{valuation_data}`, `{fundamentals_data}`, `{current_price}`, `{dma_200}`, `{rsi}`, `{stage}`, `{days_below_200dma}`, `{tech_extras}`, `{accumulated_context}`, `{investor_profile}`, `{company_profile}`

**Mandatory reasoning chain** (6 steps, must follow in order):
1. **Data Inventory**: List every data point available and missing
2. **Cross-Validation** (CRITICAL): Compare findings ACROSS prompts, identify contradictions
3. **Growth-Based Valuation Framework**: Apply correct method based on company type:
   - Growth companies: Forward PE based on profit growth guidance (table provided)
   - Banks/Financials: Price-to-Book based on ROE
   - High-debt/infra: EV/EBITDA
4. **Signal Scoring**: Score each signal with specific data point evidence
5. **Conflict Resolution**: Resolve every conflict from Step 2
6. **Final Verdict**: Only after Steps 1-5

**Weighted scoring system**:
| Signal | Weight |
|--------|--------|
| Concall/Fundamentals | 35% |
| Technical Analysis | 25% |
| Announcements/Events | 20% |
| Policy/Macro | 10% |
| Valuation | 10% |

Score mapping: >0.3 → BUY, 0 to 0.3 → WAIT (positive), -0.3 to 0 → WAIT (negative), <-0.3 → EXIT

**Alert level rules** (first match wins):
- RED: Below 200 DMA 2-3+ days with volume | Growth <20% | Stage 3 | Guidance cut >10%
- YELLOW: Stage 2 | Growth decelerating toward 20% | 200 DMA tested | Mixed signals
- GREEN: Stage 1 or 4 AND growth >20% AND reasonable valuation (ALL three required)

**Confidence calibration** (mandatory formula):
- data_score (0-0.30): All 4 sources = 0.30, missing 1 = 0.20, missing 2+ = 0.10
- alignment_score (0-0.40): All agree = 0.40, 1 conflict = 0.30, 2 = 0.20, 3+ = 0.10
- context_score (0-0.30): Context confirms = 0.30, no context = 0.15, contradicts = 0.10

**Company profile instructions**:
- Compare AI fair value against investor's valuation model
- Flag divergence and explain why
- Use investor's growth assumptions as cross-check
- Reference investor's thesis in final recommendation

**Conflict resolution rules**:
- Technical RED + Fundamental GREEN → Check stage (Stage 4 = accumulate, Stage 3 = avoid)
- Fundamental RED + Technical GREEN → EXIT (market hasn't priced in deterioration)
- Guidance cut + New orders → Weigh magnitude, check execution history

---

## 15. Analyzer Engine Logic (`analyzer/handler.py`)

### 15.1 Main `analyze()` Flow

```python
def analyze(symbol, meta, analysis_date):
    # 1. Load prompt config from S3
    config = _load_json_from_s3("prompts/_config.json")

    # 2. Load collected data from DynamoDB (NOT re-collected)
    stock_data = _get_stock_data(symbol, today)
    concall_data = _get_concall_data(symbol)

    # 3. Determine data completeness
    has_concall = len(concall_data["latest"]) > 500
    has_announcements = bool(stock_data.get("announcements"))

    # 4. Process concall (structured extraction if available)
    if has_concall:
        concall_data = _process_concall(concall_data, symbol, meta, config)

    # 5. Build template variables from all data sources
    variables = _build_variables(symbol, meta, stock_data, concall_data)

    # 6. Inject context layers
    variables["accumulated_context"] = context_manager.build_context_injection(symbol, sector)
    variables["investor_profile"] = _load_investor_profile()  # from S3
    variables["company_profile"] = _format_company_profile(_load_company_profile(symbol))  # from S3

    # 7. Run each active prompt (skip if data insufficient)
    for prompt_id in active_prompts:
        skip_reason = _should_skip_prompt(prompt_id, has_concall, has_announcements)
        if skip_reason:
            skipped_prompts[prompt_id] = skip_reason
            continue
        prompt_cfg = _load_json_from_s3(f"prompts/{prompt_id}.json")
        model = overrides.get(prompt_id, {}).get("model") or default_model
        filled = _fill_template(prompt_cfg["prompt_template"], variables)
        prompt_results[prompt_id] = _invoke_bedrock(model, filled)

    # 8. Run synthesizer with all prompt results
    synth_vars = { ...variables, all_prompt_results, skipped_prompts, data_completeness }
    synth_result = _invoke_bedrock(synth_model, synth_filled)

    # 9. Enrich with valuation confidence (second pass)
    synth_result = _enrich_valuation_confidence(synth_result, ...)

    # 10. Store in DynamoDB
    analysis_table.update_item(Key={PK, SK}, ...)

    # 11. Update persistent context memory
    context_manager.update_stock_context(symbol, meta, prompt_results, overall_alert)
```

### 15.2 Template Variable Building (`_build_variables`)

Constructs all variables available to prompts from collected data:
- `company_name`, `stock_symbol`, `sector` — from stock metadata
- `current_price`, `dma_200`, `rsi`, `volume_today`, `volume_avg` — from price collector
- `days_below_200dma`, `stage` — calculated by price collector
- `tech_extras` — additional technical data (quarterly results, 52w high/low)
- `announcements` — formatted announcement text
- `latest_concall`, `previous_concall`, `latest_quarter`, `previous_quarter` — concall transcripts
- `valuation_data` — PE, EV/EBITDA, margins, growth rates from fundamentals collector
- `fundamentals_data` — detailed fundamental metrics

### 15.3 Prompt Skip Logic (`_should_skip_prompt`)

```python
def _should_skip_prompt(prompt_id, has_concall, has_announcements):
    if prompt_id == "concall_comparison" and not has_concall:
        return "No concall transcript available"
    if prompt_id == "announcement_check" and not has_announcements:
        return "No announcements collected"
    return None  # Don't skip
```

### 15.4 Concall Processing (`_process_concall`)

Before injecting raw concall text into prompts, the system does structured extraction:
- Uses Haiku to extract key numbers, guidance, and management quotes
- Reduces token usage by summarizing 50-page transcripts into structured data
- Preserves exact quotes for tone analysis

### 15.5 Valuation Confidence Enrichment (`_enrich_valuation_confidence`)

Post-processes synthesizer output to ensure:
- `valuation_analysis` block exists with method, fair value, verdict
- `confidence_breakdown` exists with formula calculation
- If synthesizer missed these, a second Bedrock call fills them in

---

## 16. Context Memory Logic (`context_manager.py`)

### 16.1 Building Context Injection

```python
def build_context_injection(symbol, sector):
    stock_ctx = load_stock_context(symbol)   # DynamoDB CONTEXT#latest
    sector_ctx = load_sector_context(sector)  # DynamoDB CONTEXT#latest

    # 1. Quarterly trend comparison table (from actual data)
    # 2. Valuation history snapshots
    # 3. Alert + tone trends
    # 4. Guidance tracking + earnings trajectory
    # 5. Active red flags (capped at 5)
    # 6. Watch items
    # 7. Key facts — filtered by TTL, grouped by category, with age
    # 8. Sector context (health, headwinds, tailwinds)
    # Cap total at 3500 chars
```

### 16.2 Updating Stock Context

After each analysis run:
```python
def update_stock_context(symbol, meta, prompt_results, overall_alert, model_id, stock_data):
    existing = load_stock_context(symbol)

    # QUANTITATIVE (no AI):
    # 1. Append alert to alert_history (cap 8)
    # 2. Append valuation snapshot from yfinance data (cap 6, dedupe by date)
    # 3. Append quarterly metrics from screener data (cap 6, dedupe by quarter)
    # 4. Update technical patterns (stage, RSI, days below DMA)
    # 5. Update price levels (support/resistance, cap 3 each)

    # QUALITATIVE (Haiku extraction):
    # 1. Management tone, guidance tracking, earnings trajectory
    # 2. key_facts: structured { category, text, date, ttl_days, confidence }
    #    - Merge new facts with existing
    #    - Expire facts where (today - date) > ttl_days
    #    - Cap at 20 active facts, sorted by recency then confidence
    # 3. Red flags: merge, dedupe, cap 5
    # 4. Resolved items: track last 5

    # Store both CONTEXT#latest (fast reads) and CONTEXT#{date} (history)
```

### 16.3 Sector Context Updates

```python
def update_sector_context(sector, stock_results_map):
    # 1. Collect alert levels → compute distribution { green: N, yellow: N, red: N }
    # 2. Track contributing stocks
    # 3. AI synthesizes: sector_health, tailwinds, headwinds, divergent stocks, trend
    # 4. Store with contributing_stocks and alert_distribution metadata
```

### 16.4 Qualitative Extraction Schema

The AI is instructed to return `key_facts` in this fixed schema:
```json
{
  "category": "risk | catalyst | guidance | event | strategic_shift",
  "text": "concise fact",
  "date": "2026-04-09",
  "ttl_days": 90,
  "confidence": 0.8
}
```

TTL guidelines: 30d for short-term events, 90d for guidance/catalysts, 180d for strategic shifts.

---

## 17. Profile Processing Logic (`profile/handler.py`)

### 17.1 Request Handling

```python
def handler(event, context):
    if method == "GET":
        # Read profile from S3 for UI display
        return load_profile(symbol)

    if method == "POST":
        # 1. Content hash check (skip if duplicate)
        # 2. Parse based on type (valuation vs research)
        # 3. Merge with existing profile
        # 4. Save to S3
        # 5. Trigger single-stock reanalysis (async)
```

### 17.2 CSV Valuation Parser (`parse_valuation_csv`)

Deterministic parsing — NO AI for numbers:
1. Try tab-delimited, fall back to comma if max columns ≤ 1
2. Detect year headers (first row with `20\d{2}` pattern)
3. Detect "Buying Price" side-table column from header row
4. Parse financial rows by label matching:
   - `sales`, `sales growth`, `opm`, `operating profit`, `net profit`, `pe`, `market cap`, `share price`, `pat growth`, `interest`, `depreciation`, `pbt`, `tax%`
5. Extract buying price/CAGR pairs from side-table columns
6. Collect free-text notes (capex, guidance, tracking items)
7. Use Haiku ONLY for structuring free-text notes into JSON

### 17.3 Research Document Extractor (`extract_research_profile`)

Uses Sonnet to extract structured profile from plain text:
- Business overview, founding, headquarters
- Revenue segments with growth driver flags
- Growth triggers, competitive advantages
- Management track record, investment thesis
- Historical concall insights

### 17.4 HTML Stripping (`_strip_html`)

Regex-based approach for Google Docs HTML:
1. Extract `<body>` content only
2. Remove `<script>`, `<style>`, `<template>` blocks
3. Convert block tags (`<p>`, `<div>`, `<h1>`-`<h6>`, `<li>`, `<tr>`, `<hr>`) to newlines
4. Convert `<td>` to tabs (preserves table structure)
5. Strip remaining tags, decode HTML entities
6. Clean up whitespace

### 17.5 Single-Stock Reanalysis Trigger

```python
def _trigger_single_stock_analysis(symbol):
    lambda_client.invoke(
        FunctionName=ANALYZER_FUNCTION_NAME,
        InvocationType="Event",  # async — don't block upload response
        Payload=json.dumps({"symbols": [symbol]}),
    )
```

---

## 18. Data Flow Summary

```
Daily 4 PM IST (or manual trigger)
    │
    ▼
Step Functions: GetPortfolio → Map(per stock)
    │
    ├── Parallel: 4 Collectors → DynamoDB + S3
    │
    └── Analyzer:
        ├── Read collected data (DynamoDB)
        ├── Read context memory (DynamoDB Context table)
        ├── Read investor profile (S3: prompts/investor-profile.md)
        ├── Read company profile (S3: profiles/{SYMBOL}.json)
        ├── Run: technical_analysis (Haiku) — pure price/volume
        ├── Run: announcement_check (Haiku) — events + investor_profile + context
        ├── Run: concall_comparison (Sonnet) — transcripts + investor_profile + company_profile + context
        ├── Run: policy_impact (Sonnet) — macro + investor_profile + context
        ├── Run: synthesizer (Sonnet) — ALL results + ALL context + company_profile
        ├── Enrich valuation confidence
        ├── Store results → DynamoDB AnalysisResults
        └── Update context → DynamoDB Context table

Profile Upload (valuation CSV or research HTML)
    │
    ├── Parse + merge → S3 profiles/{SYMBOL}.json
    └── Async invoke AnalyzerFunction (single stock, no collection)
        └── Uses existing collected data + new profile

Frontend reads:
    ├── GET /analysis → all stock results for dashboard
    ├── GET /analysis/{symbol} → single stock detail
    └── GET /profile/{symbol} → "Your Model & Research" section
```
