# Stock_Master

AI-powered stock monitoring dashboard for ~30 NSE stocks. Runs daily multi-dimensional analysis via AWS Bedrock with persistent context memory that gets smarter over time.

## What It Does

Every weekday at 4:00 PM IST (after market close), the system automatically:

1. **Collects data** for each stock in your portfolio — prices, technical indicators, corporate announcements, and earnings call transcripts
2. **Runs 4 AI analysis prompts** per stock — technical analysis (with stage classification), announcement check, concall comparison, policy impact
3. **Injects accumulated context** from previous runs — guidance tracking, management tone history, unresolved red flags, sector intelligence
4. **Applies investor profile** — technofunda growth investor rules: >20% growth filter, Stage 1-4 system, 200 DMA stop-loss, base-case valuation framework
5. **Synthesizes a final verdict** — alert level (green/yellow/red) mapped to investor's rules with actionable recommendation
6. **Updates the context memory** — extracts key facts from today's analysis and persists them for future runs

The dashboard at [CloudFront URL] shows all stocks with color-coded alerts. Click any stock to see the full analysis breakdown with expandable details.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        Frontend (S3 + CloudFront)                   │
│  React + TypeScript + Vite                                          │
│  Dashboard → Alert Cards → Stock Detail (expandable prompt results) │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ API Gateway
┌──────────────────────────────┴──────────────────────────────────────┐
│                         API Layer (Lambda)                           │
│  GET /stocks          POST /stocks         DELETE /stocks/{symbol}   │
│  GET /analysis        GET /analysis/{sym}  POST /analyze             │
│  POST /upload                                                        │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
┌──────────────────────────────┴──────────────────────────────────────┐
│              Step Functions Pipeline (Per-Stock Parallel)            │
│                                                                      │
│  GetPortfolio → Map (per stock, maxConcurrency=10)                  │
│                   ├── Parallel Collectors                            │
│                   │     ├── Price Collector (yfinance)               │
│                   │     ├── Announcement Collector (screener.in)     │
│                   │     └── Concall Collector (screener.in → BSE)    │
│                   └── Analyzer (Bedrock)                             │
│                         ├── Load Context Memory                      │
│                         ├── Load Investor Profile                    │
│                         ├── Run 4 Prompts + Synthesizer              │
│                         └── Update Context Memory                    │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
┌──────────────────────────────┴──────────────────────────────────────┐
│                         Storage Layer                                │
│                                                                      │
│  DynamoDB:                          S3:                              │
│  ├── StockMaster-Portfolio          ├── concalls/{sym}/{date}.txt    │
│  ├── StockMaster-AnalysisResults    ├── announcements/{sym}/{date}   │
│  ├── StockMaster-ConcallHistory     ├── prices/{sym}/{date}.csv      │
│  └── StockMaster-Context            ├── prompts/*.json               │
│      (persistent memory layer)      └── prompts/investor-profile.md  │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Investor Profile

The system is configured for a **technofunda small-cap growth investor**. Every prompt receives the investor profile and frames analysis accordingly.

### Core Rules
- **Growth filter:** Revenue AND profit growth >20% YoY required
- **Stage system:** Stocks classified into Stage 1 (uptrend), 2 (topping), 3 (downtrend), 4 (bottoming)
- **Entry:** Stage 4 and Stage 1 only
- **Avoid:** Stage 2 and Stage 3
- **Hard stop-loss:** Stock below 200 DMA for 2-3 days with volume breakdown → EXIT immediately
- **Re-entry:** Only if stock reclaims 200 DMA for 4-5 days with sustained volume + positive cash flow
- **Valuation:** Management guidance minus 5% (base case) → forward EBITDA → PAT → assign EV/EBITDA (capital intensive) or PE (others) → 2-year target
- **Profit booking:** When price reaches or exceeds 2-year forward valuation

### Alert Level Mapping
| Alert | Meaning | Action |
|-------|---------|--------|
| **RED** | Below 200 DMA 2-3 days + volume breakdown OR growth <20% OR Stage 3 | **EXIT** |
| **YELLOW** | Stage 2 OR growth decelerating toward 20% OR 200 DMA being tested | **WATCH / DON'T ADD** |
| **GREEN** | Stage 1/4 + growth >20% + reasonable valuation | **ACCUMULATE** |

### Technical Data Per Stock
The price collector computes and stores:
- Current price, 200 DMA, RSI-14, 30-day avg volume, today's volume
- **Stage classification** (1/2/3/4) based on price vs 200 DMA slope
- **Consecutive days below 200 DMA** — triggers stop-loss alert at 2-3 days

---

## Context Memory Layer

The key differentiator. Each analysis run reads from and writes to a persistent context memory, making the AI smarter over time.

### How It Works

```
Before Prompts:                          After Prompts:
┌─────────────┐                          ┌─────────────┐
│ Context DB   │──→ Load stock context    │ Prompt       │──→ Nova Micro extracts
│ (historical) │──→ Load sector context   │ Results      │    key facts
└─────────────┘         │                 └─────────────┘         │
                        ▼                                         ▼
              Inject {accumulated_context}              Merge with existing context
              into all prompt templates                 Save to Context DB
```

### What Gets Tracked Per Stock

| Field | Example |
|-------|---------|
| `alert_history` | `["green", "green", "yellow", "red"]` — trend over quarters |
| `guidance_tracking` | `"Revenue: 15% → 12% → 10% (3 consecutive downgrades)"` |
| `management_tone_history` | `["Q1: Bullish", "Q2: Cautious", "Q3: Concerned"]` |
| `unresolved_red_flags` | `["Working capital stretch (OCF/EBITDA at 0.1x)"]` |
| `resolved_items` | `["Raw material cost concern — now stabilized"]` |
| `technical_patterns` | `{"last_rsi_oversold": "2026-02-15 (bounced 12%)"}` |
| `investor_watch_items` | `["Will management maintain FY26 guidance in Q4?"]` |

### What Gets Tracked Per Sector

| Field | Example |
|-------|---------|
| `sector_health` | `"Strong — government capex driving demand"` |
| `common_tailwinds` | `["PLI scheme benefits", "Grid infrastructure push"]` |
| `common_headwinds` | `["Commodity inflation", "Working capital cycles elongating"]` |
| `macro_environment` | `"Interest rates stable, rupee at 84-85"` |

### Why This Matters

| Without Context | With Context |
|----------------|-------------|
| "RSI is 35, stock is bearish" | "RSI approaching 30 where it bounced 12% last month. But fundamental deterioration (3 quarters worsening) suggests weaker bounce this time." |
| "Management tone is cautious" | "This is the 3rd consecutive quarter of tone downgrade (Bullish → Cautious → Concerned). Credibility gap widening — promised margin recovery in Q2, still undelivered." |
| "New order worth ₹150 Cr" | "Order adds to growing BESS pipeline (₹152 Cr + ₹292 Cr option). Combined with ₹34 Cr reactor orders, revenue visibility improving. But watch execution — previous export orders were delayed." |

---

## AI Prompts

4 analysis prompts + 1 synthesizer, stored as JSON in `prompts/`. Each prompt receives raw data + accumulated context.

| Prompt | Model | What It Analyzes |
|--------|-------|-----------------|
| `technical_analysis` | Nova Micro | Price vs 200 DMA, RSI, volume confluence, stage classification (1/2/3/4), days below 200 DMA, trading signals |
| `announcement_check` | Claude Sonnet | Event classification, materiality assessment, order/contract analysis, legal/regulatory risks |
| `concall_comparison` | Claude Sonnet | Guidance tracking, management tone shifts, KPI changes, red flags, strategic direction |
| `policy_impact` | Claude Sonnet | Policy transmission mechanisms, sector vs company impact, second-order effects |
| `synthesizer` | Claude Sonnet | Aggregates all 4 results + context history + investor profile → alert level per investor's rules + recommendation |

### Adding a New Prompt

1. Create `prompts/my_analysis.json` (see `prompts/README.md` for template)
2. Add `"my_analysis"` to `active_prompts` in `prompts/_config.json`
3. `make deploy`

---

## Data Sources

| Data | Source | Method |
|------|--------|--------|
| Prices & technicals | yfinance | `{symbol}.NS` — 1 year history, computes RSI-14, 200 DMA |
| Announcements | screener.in | Scrapes company page announcements section (recent tab, no login) |
| Concall transcripts | screener.in → BSE | Finds PDF links on screener.in, downloads from BSE, extracts text via pypdf |
| Concall (fallback) | Manual upload | POST /upload with PDF → Textract → S3 |

---

## DynamoDB Schema

### StockMaster-Portfolio
| PK | SK | Key Fields |
|----|-----|-----------|
| `USER#default` | `STOCK#{symbol}` | symbol, companyName, industry, addedDate |

### StockMaster-AnalysisResults
| PK | SK | Key Fields |
|----|-----|-----------|
| `STOCK#{symbol}` | `DATE#{YYYY-MM-DD}` | overallAlertLevel, summary, actionRecommendation, promptResults, technicalData (price, dma200, rsi, volume, stage, daysBelowDma200) |

### StockMaster-ConcallHistory
| PK | SK | Key Fields |
|----|-----|-----------|
| `STOCK#{symbol}` | `CONCALL#{date}#{label}` | quarter, source, s3Key, pdfUrl |

### StockMaster-Context
| PK | SK | Key Fields |
|----|-----|-----------|
| `STOCK#{symbol}` | `CONTEXT#latest` | Accumulated stock intelligence (always current) |
| `STOCK#{symbol}` | `CONTEXT#{YYYY-MM-DD}` | Dated snapshot (audit trail) |
| `SECTOR#{sector}` | `CONTEXT#latest` | Shared sector intelligence |

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/stocks` | List portfolio stocks |
| POST | `/stocks` | Add stock `{symbol, companyName, industry}` |
| DELETE | `/stocks/{symbol}` | Remove stock |
| GET | `/analysis` | All stocks latest analysis |
| GET | `/analysis/{symbol}` | Single stock full analysis |
| POST | `/analyze` | Trigger Step Functions pipeline |
| POST | `/upload` | Upload concall PDF |

---

## Project Structure

```
Stock_Master/
├── Makefile
├── README.md
├── context_memory_design.md        # Design doc for context memory layer
│
├── infra/                          # AWS CDK (TypeScript)
│   ├── bin/app.ts
│   └── lib/stock-master-stack.ts   # All AWS resources
│
├── frontend/                       # Vite + React (TypeScript)
│   └── src/
│       ├── api/client.ts           # API client + types
│       ├── components/
│       │   ├── StockDetail.tsx     # Full analysis view with expandable details
│       │   ├── StockSearch.tsx     # Add stock with autocomplete
│       │   ├── UploadConcall.tsx   # PDF upload
│       │   └── ReanalyzeButton.tsx # Trigger re-analysis
│       └── pages/
│
├── backend/
│   ├── requirements.txt
│   ├── layers/common/              # Shared Lambda layer (yfinance, boto3, etc.)
│   └── functions/
│       ├── portfolio/handler.py    # CRUD for stock portfolio
│       ├── collector/
│       │   ├── price_collector.py          # yfinance → RSI, 200 DMA, volume
│       │   ├── announcement_collector.py   # screener.in → announcements
│       │   └── concall_collector.py        # screener.in → BSE PDFs → text
│       ├── analyzer/
│       │   ├── handler.py                  # Bedrock AI analysis engine
│       │   └── context_manager.py          # Persistent context memory
│       ├── analysis/handler.py             # Read-only API for results
│       ├── orchestrator/handler.py         # Reads portfolio for pipeline
│       └── upload/handler.py               # Concall PDF upload + Textract
│
├── prompts/                        # Extensible AI prompt configs
│   ├── _config.json                # Active prompts, model overrides
│   ├── investor-profile.md         # Investor style + rules (injected into all prompts)
│   ├── technical_analysis.json     # Price action + momentum + volume + stage
│   ├── announcement_check.json     # Event-driven materiality analysis
│   ├── concall_comparison.json     # Guidance tracking + tone shifts
│   ├── policy_impact.json          # Macro/policy transmission analysis
│   └── synthesizer.json            # Final verdict (uses investor's alert rules)
│
├── agents/                         # AIM Agent for interactive analysis
│   └── stock-analyst.agent-spec.json
├── agent-sops/
│   └── stock-analysis.sop.md      # Standardized deep-dive workflow
└── context/
    └── stock-analyst/architecture.md
```

---

## AWS Resources

| Resource | Service | Purpose |
|----------|---------|---------|
| StockMasterStack | CloudFormation | All infrastructure |
| StockMaster-Portfolio | DynamoDB | Stock portfolio |
| StockMaster-AnalysisResults | DynamoDB | Daily analysis results |
| StockMaster-ConcallHistory | DynamoDB | Concall metadata |
| StockMaster-Context | DynamoDB | Persistent AI memory |
| DataBucket | S3 | Raw data, concalls, prompts |
| FrontendBucket | S3 | React build |
| Distribution | CloudFront | Frontend CDN |
| StockMasterApi | API Gateway | REST API |
| StockMaster-AnalysisPipeline | Step Functions | Per-stock parallel pipeline |
| DailyAnalysisRule | EventBridge | 4:00 PM IST weekday trigger |
| 8 Lambda functions | Lambda | All compute |

---

## Deployment

```bash
# Prerequisites: AWS credentials, Node.js 18+, Python 3.11+, CDK CLI

# Deploy everything (backend + frontend + prompts)
make deploy

# Run frontend locally
make dev

# Tear down all resources
make destroy
```

---

## Cost Estimate (~30 stocks daily)

| Component | Estimated Cost |
|-----------|---------------|
| Bedrock (Claude Sonnet × 4 prompts × 30 stocks) | ~$0.50-1.00/day |
| Bedrock (Nova Micro — technical + context extraction) | ~$0.01/day |
| DynamoDB (PAY_PER_REQUEST) | ~$0.01/day |
| Lambda | Free tier |
| S3 + CloudFront | ~$0.05/day |
| **Total** | **~$0.60-1.10/day** |
