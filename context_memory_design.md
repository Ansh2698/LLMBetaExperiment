# Stock_Master — Making the Analysis Smarter with Context Memory

## Executive Summary

Your current architecture runs 4 independent, stateless prompts per stock every day. Each run starts from zero — the AI has no memory of what it found yesterday, last week, or last quarter. This is why the analysis feels repetitive and lacks depth.

The fix: **add a persistent context memory layer** that accumulates intelligence over time, per stock and per sector. No new services needed — just one DynamoDB table, one new module, and small changes to the existing analyzer.

---

## What's Wrong Today (Root Cause Analysis)

### Problem 1: Zero Memory Between Runs

Your `analyzer/handler.py` loads raw data, fills prompt templates, calls Bedrock, and stores results. But it never reads previous results. So the AI can never say:

- *"Management has downgraded revenue guidance for 3 consecutive quarters (15% → 12% → 10%)"*
- *"This is the second time in 4 quarters that the company missed its own margin guidance"*
- *"RSI dropped below 30 last month and the stock bounced — similar setup forming now"*

The concall_comparison prompt compares latest vs previous quarter, but that's just 2 data points. Real insight comes from tracking patterns across 4-8 quarters.

### Problem 2: No Cross-Stock Intelligence

You have ~30 stocks. Many are in the same sector. Today, `policy_impact` runs independently for each stock with the same macro data. If 10 stocks are in IT services, the AI analyzes "rupee depreciation impact on IT" 10 separate times, potentially giving slightly different answers each time.

There's no shared sector context like: *"IT sector is seeing margin pressure from wage inflation — this is the 3rd quarter of this trend"*.

### Problem 3: Synthesizer Lacks Depth

The synthesizer gets 4 prompt results and combines them. But it has no historical baseline. It can't distinguish between:
- A stock that's been consistently green for 6 months (stable, low attention needed)
- A stock that just flipped from red to green (potential turnaround, high attention needed)

### Problem 4: Prompt Templates Are Static

Every stock gets the exact same prompt regardless of what's already known. A stock with a known working capital issue should have the AI specifically check if that issue is improving — but the prompt doesn't know about it.

---

## Proposed Solution: Context Memory Layer

### Architecture Change

```mermaid
graph TB
    subgraph "Current Flow (Stateless)"
        A1[Raw Data] --> B1[Prompt Template] --> C1[Bedrock] --> D1[Result]
    end

    subgraph "Proposed Flow (Context-Aware)"
        A2[Raw Data] --> MIX[Merge]
        CTX_LOAD[Load Stock Context<br/>+ Sector Context<br/>from DynamoDB] --> MIX
        MIX --> B2[Prompt Template<br/>+ Injected Context] --> C2[Bedrock] --> D2[Result]
        D2 --> EXTRACT[Context Extractor<br/>Nova Micro]
        EXTRACT --> CTX_SAVE[Save Updated Context<br/>to DynamoDB]
    end

    style CTX_LOAD fill:#e1f5fe
    style CTX_SAVE fill:#e1f5fe
    style EXTRACT fill:#fff3e0
```

### New DynamoDB Table: `StockMaster-Context`

| PK | SK | Data |
|----|-----|------|
| `STOCK#RELIANCE` | `CONTEXT#latest` | Accumulated stock intelligence (always current) |
| `STOCK#RELIANCE` | `CONTEXT#2026-04-04` | Dated snapshot (audit trail) |
| `SECTOR#IT` | `CONTEXT#latest` | Shared sector intelligence |
| `SECTOR#IT` | `CONTEXT#2026-04-04` | Dated sector snapshot |

### What Gets Stored Per Stock

```json
{
  "management_tone_history": [
    "Q1 FY25: Bullish — confident on 15% revenue growth",
    "Q2 FY25: Cautiously optimistic — lowered to 12%",
    "Q3 FY25: Concerned — further cut to 10%, blamed macro"
  ],
  "guidance_tracking": {
    "revenue": "15% → 12% → 10% (3 consecutive downgrades)",
    "margin": "Guided 22% EBITDA, delivered 20.5% → 19.8% → 19.1%",
    "met_vs_missed": "Met 1 of 3 quarters, missed 2"
  },
  "key_recurring_themes": [
    "Working capital pressure (first raised Q1, still unresolved)",
    "Capex cycle peaking (management says FY26 is peak year)",
    "Export order book growing but execution delayed"
  ],
  "unresolved_red_flags": [
    "Debt-to-equity rising for 3 quarters (0.4 → 0.5 → 0.6)",
    "Promoter pledge increased from 5% to 8%"
  ],
  "resolved_items": [
    "Q1 concern about raw material costs — now stabilized"
  ],
  "technical_patterns": {
    "last_rsi_oversold": "2026-02-15 (bounced 12% in 3 weeks)",
    "200dma_crossovers": "Crossed below on 2026-03-01, still below",
    "support_resistance": "Strong support at 2400, resistance at 2650"
  },
  "earnings_trajectory": "Deteriorating — 3 consecutive quarters of margin compression",
  "alert_history": ["Q1: green", "Q2: yellow", "Q3: red"],
  "investor_watch_items": [
    "Will management maintain or cut FY26 guidance in Q4 concall?",
    "Debt reduction plan — any concrete timeline?",
    "New export order execution — first delivery expected Q4"
  ]
}
```

### What Gets Stored Per Sector

```json
{
  "sector_health": "Stable with pockets of stress",
  "active_policies": [
    "PLI scheme Phase 2 — benefiting large players, neutral for mid-caps",
    "Import duty hike on finished goods — positive for domestic manufacturers"
  ],
  "macro_environment": "Rupee stable at 84-85, interest rates on hold, inflation moderating",
  "common_tailwinds": [
    "Government capex push continuing",
    "China+1 benefiting order books"
  ],
  "common_headwinds": [
    "Wage inflation across sector (8-10% YoY)",
    "Working capital cycles elongating"
  ],
  "divergences": [
    "RELIANCE outperforming sector due to Jio + retail",
    "BPCL underperforming — refining margins compressed"
  ],
  "last_updated": "2026-04-04"
}
```

---

## How Each Prompt Gets Smarter

### 1. Concall Comparison — Before vs After

**Before (today):**
> "Compare latest concall with previous concall"
> → AI sees 2 transcripts, gives a comparison

**After (with context):**
> "Compare latest concall with previous concall. Here is the accumulated context from the last 4 quarters of tracking this stock: [management_tone_history, guidance_tracking, unresolved_red_flags, investor_watch_items]"
> → AI can now say: *"This is the 3rd consecutive quarter of guidance downgrades. The working capital issue raised in Q1 FY25 remains unresolved despite management's Q2 promise to address it by Q3. Credibility gap is widening."*

### 2. Technical Analysis — Before vs After

**Before:**
> "RSI is 35, price is below 200 DMA"
> → Generic: "Stock is in bearish territory"

**After:**
> "RSI is 35, price is below 200 DMA. Historical context: Last time RSI hit 30 (Feb 2026), stock bounced 12% in 3 weeks. Stock crossed below 200 DMA on March 1 and hasn't recovered. Alert history: green → yellow → red over last 3 quarters."
> → *"RSI approaching the 30 level where we saw a strong bounce last month. However, the fundamental deterioration (3 quarters of worsening alerts) suggests this time the technical bounce may be weaker. Watch for volume confirmation before acting."*

### 3. Announcement Check — Before vs After

**Before:**
> "Here are 10 announcements, analyze them"
> → Analyzes each in isolation

**After:**
> "Here are 10 announcements. Context: Company has been flagged for rising debt (0.4 → 0.6 D/E) and delayed export order execution. Watch specifically for: debt reduction updates, export delivery milestones, promoter pledge changes."
> → AI specifically hunts for information about known concerns, doesn't waste time on routine filings

### 4. Policy Impact — Before vs After

**Before:**
> Runs independently for each stock in the same sector, potentially giving inconsistent answers

**After:**
> "Sector context: [shared sector intelligence]. This stock's specific exposure: [from stock context]"
> → Consistent sector-level analysis + stock-specific impact assessment. Runs the heavy sector analysis once, injects the result into each stock.

### 5. Synthesizer — Before vs After

**Before:**
> "Here are 4 prompt results, give me an overall alert"
> → Point-in-time snapshot, no trend awareness

**After:**
> "Here are 4 prompt results. Alert history for this stock: [green, green, yellow, red]. Earnings trajectory: deteriorating. Unresolved red flags: [list]. Investor watch items from last run: [list]."
> → *"This stock has been on a deteriorating trajectory for 3 quarters. Today's analysis confirms the trend is continuing — no reversal signals yet. The working capital issue and rising debt remain unresolved. Downgrading from 'watch' to 'reduce exposure'."*

---

## Implementation Plan (3 Changes)

### Change 1: New File — `backend/functions/analyzer/context_manager.py`

A module with these functions:
- `load_stock_context(symbol)` → reads from Context table
- `load_sector_context(sector)` → reads from Context table
- `build_context_injection(symbol, sector)` → formats context as a string to inject into prompts
- `update_stock_context(symbol, meta, analysis_results)` → uses Nova Micro to extract key facts from today's results, merges with previous context, saves
- `update_sector_context(sector, stock_results)` → after all stocks in a sector are analyzed, synthesizes sector-level context

The context extraction uses a cheap Bedrock call (Nova Micro) to intelligently merge new findings with historical context — not just appending, but updating status of known issues, marking resolved items, tracking trends.

### Change 2: Modify `backend/functions/analyzer/handler.py`

Two additions to the `analyze()` function:

**Before running prompts** — load and inject context:
```python
# Load accumulated context
context_injection = context_manager.build_context_injection(symbol, sector)

# Add to template variables
variables["accumulated_context"] = context_injection
```

**After synthesizer runs** — extract and save context:
```python
# Update persistent context with today's findings
context_manager.update_stock_context(symbol, meta, prompt_results)
```

Each prompt template gets a new placeholder `{accumulated_context}` appended to its instructions.

### Change 3: Modify `infra/lib/stock-master-stack.ts`

- Add `StockMaster-Context` DynamoDB table (same PK/SK pattern as others)
- Grant read/write to the analyzer Lambda
- Add `CONTEXT_TABLE` environment variable

---

## Cost Impact

- **DynamoDB**: ~60 items written per day (30 stocks × 2 writes: latest + dated snapshot) + sector contexts. Negligible cost on PAY_PER_REQUEST.
- **Bedrock (context extraction)**: 30 Nova Micro calls/day for stock context extraction (~$0.001/day). One sector context call per unique sector (~5-8 calls, ~$0.0003/day).
- **Total additional cost**: Less than $0.01/day.

---

## What This Enables (That's Impossible Today)

| Capability | Today | With Context Memory |
|-----------|-------|-------------------|
| Track guidance over multiple quarters | ❌ Only latest vs previous | ✅ Full trail across all tracked quarters |
| Detect management credibility gaps | ❌ No history | ✅ "Promised X in Q2, didn't deliver in Q3 or Q4" |
| Technical pattern recognition | ❌ Single snapshot | ✅ "Last time RSI hit this level, stock bounced 12%" |
| Consistent sector analysis | ❌ Runs independently per stock | ✅ Shared sector context, analyzed once |
| Track red flag resolution | ❌ Flags raised and forgotten | ✅ Flags persist until explicitly resolved |
| Alert trend awareness | ❌ Each day is independent | ✅ "3rd consecutive red alert — deteriorating" |
| Targeted announcement scanning | ❌ Generic analysis | ✅ Hunts for updates on known concerns |
| Synthesizer with historical baseline | ❌ Point-in-time only | ✅ Trend-aware recommendations |

---

## Prompt Template Changes

Each existing prompt gets a small addition at the end of its template:

```
ACCUMULATED INTELLIGENCE (from previous analysis runs):
{accumulated_context}

Use this context to:
- Track trends and changes over time (don't just analyze today's data in isolation)
- Check if previously identified red flags have been resolved or worsened
- Compare current findings against historical patterns
- Provide deeper, more specific insights based on what's already known
- If this is the first run (no context), analyze normally
```

This is backward-compatible — if `accumulated_context` is empty (first run), the prompt works exactly as it does today.

---

## Sequence Diagram — Enhanced Analysis Flow

```mermaid
sequenceDiagram
    participant SF as Step Functions
    participant AZ as Analyzer Lambda
    participant CTX as Context Table
    participant BR as Bedrock
    participant AR as Analysis Table

    SF->>AZ: Analyze RELIANCE
    AZ->>CTX: Load stock context (RELIANCE)
    AZ->>CTX: Load sector context (Energy)
    Note over AZ: Inject context into all prompt templates
    
    loop For each active prompt
        AZ->>BR: Run prompt (raw data + accumulated context)
        BR-->>AZ: Structured JSON result
    end
    
    AZ->>BR: Run synthesizer (all results + context)
    BR-->>AZ: Final alert + recommendation
    
    AZ->>AR: Store analysis results
    
    Note over AZ: Post-analysis context extraction
    AZ->>BR: Extract key facts (Nova Micro, cheap)
    BR-->>AZ: Updated context JSON
    AZ->>CTX: Save stock context (latest + dated snapshot)
```

---

## Future Extensions (Once Context Memory Exists)

Once you have the memory layer, these become easy additions:

1. **Earnings Scorecard Prompt** — new prompt that reads `guidance_tracking` from context and scores management on delivery vs promises
2. **Cross-Stock Correlation** — sector context enables detecting when multiple stocks in a sector are simultaneously deteriorating
3. **Watchlist Auto-Priority** — stocks with worsening alert_history get analyzed first or with more expensive models
4. **Quarterly Review Generator** — a prompt that reads 3 months of context snapshots and generates a quarterly investment review per stock
5. **Context-Driven Alerts** — instead of just red/yellow/green, alert on specific context changes: "Promoter pledge increased for 2nd consecutive quarter"
