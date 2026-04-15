# Stock Analysis SOP

## Overview
Standardized workflow for analyzing a stock from the StockMaster portfolio. Performs concall comparison, announcement analysis, technical analysis, and policy impact assessment — then synthesizes a final investment view. Use this when you want a deep, interactive analysis of one or more stocks beyond the precomputed daily pipeline results.

## Parameters

- **stock_symbol** (required): NSE stock symbol (e.g., QPOWER, INFY, APTUS)
- **analysis_focus** (optional, default: "full"): "full" for all dimensions, or specific: "concall", "announcements", "technical", "policy"
- **compare_with** (optional): Another stock symbol to compare against

**Constraints for parameter acquisition:**
- If all required parameters are already provided, You MUST proceed to the Steps
- If any required parameters are missing, You MUST ask for them before proceeding
- When asking for parameters, You MUST request all parameters in a single prompt
- When asking for parameters, You MUST use the exact parameter names as defined

## Steps

### 1. Data Collection
Gather all available data for the stock from DynamoDB and S3.

**Constraints:**
- You MUST query the StockMaster-AnalysisResults table for the latest analysis record (PK=STOCK#{symbol}, SK=DATE#{today})
- You MUST query the StockMaster-ConcallHistory table for the 2 most recent concalls
- You MUST fetch the concall text files from S3 (concalls/{symbol}/ prefix)
- You MUST fetch the announcement JSON from S3 (announcements/{symbol}/ prefix)
- You MUST fetch the price CSV from S3 (prices/{symbol}/ prefix)
- You SHOULD also check the precomputed promptResults from the pipeline for reference
- You MUST NOT proceed if no data exists because the analysis requires pipeline data — inform the user to run the pipeline first

### 2. Concall Deep Dive
Analyze the latest earnings call transcript and compare with the previous quarter.

**Constraints:**
- You MUST read the full concall text (not truncated) from S3
- You MUST extract specific numbers: revenue, EBITDA, margins, order book, capex guidance
- You MUST compare guidance vs actual delivery (did they meet/exceed/miss?)
- You MUST assess management tone: bullish/cautious/bearish with evidence (exact quotes)
- You MUST identify red flags: guidance ambiguity, contradictions, weak Q&A answers
- You MUST track strategic shifts: new segments, acquisitions, capex changes
- You SHOULD highlight the 3-5 most important takeaways
- You MUST NOT give generic summaries because the value is in specific numbers and management quotes — cite specific numbers and quotes from the transcript

### 3. Announcement Analysis
Analyze recent corporate announcements for material impact.

**Constraints:**
- You MUST classify each announcement: order win, regulatory, legal, corporate action, etc.
- You MUST assess materiality: estimate revenue impact as % of annual revenue where possible
- You MUST identify order/contract details: deal size, execution timeline, margin profile
- You MUST flag legal/regulatory risks with severity assessment
- You SHOULD compare announcement flow vs previous periods (improving/deteriorating)
- You MUST NOT treat all announcements equally because only material events move stock prices — focus on material ones

### 4. Technical Analysis
Evaluate price action, momentum, and volume signals.

**Constraints:**
- You MUST analyze: price vs 200 DMA, RSI, volume patterns
- You MUST assess trend strength and direction
- You MUST check for signal confluence (trend + momentum + volume alignment)
- You MUST identify: accumulation/distribution, breakout/breakdown signals
- You SHOULD provide specific price levels for support/resistance
- You MUST NOT just describe indicators because raw numbers without interpretation are useless — interpret what they mean for the trade

### 5. Policy & Macro Assessment
Evaluate government policy and macro factors affecting the stock.

**Constraints:**
- You MUST identify sector-specific policies (PLI, tariffs, regulations)
- You MUST assess transmission mechanism: how policy flows to company earnings
- You MUST distinguish company-specific vs sector-wide impact
- You MUST identify second-order effects (input costs, demand shifts, competition)
- You SHOULD assess policy trajectory: stable/improving/deteriorating

### 6. Synthesis & Investment View
Combine all analyses into a final investment recommendation.

**Constraints:**
- You MUST assign an overall alert level: GREEN / YELLOW / RED
- You MUST provide a clear action: BUY / HOLD / ACCUMULATE / REDUCE / SELL
- You MUST explain the key thesis in 3-5 sentences with specific evidence
- You MUST list the top 3 risks and top 3 catalysts
- You MUST specify what to monitor in the next quarter
- If compare_with was provided, You MUST include a comparative assessment
- You MUST NOT give wishy-washy conclusions because investors need clear direction — take a clear stance with reasoning

### 7. Save Analysis
Persist the analysis for future reference.

**Constraints:**
- You MUST save the complete analysis to a markdown file at: analysis/{symbol}_{date}.md
- You MUST include all sections with specific numbers and evidence
- You SHOULD include a sources section listing data timestamps

## Examples

### Example 1: Full Analysis
**Input:**
- stock_symbol: "QPOWER"
- analysis_focus: "full"

**Expected Behavior:**
Agent collects all data from DynamoDB/S3, reads full concall transcripts, analyzes announcements, checks technicals, assesses policy impact, and produces a comprehensive investment view with specific numbers, quotes, and a clear recommendation.

### Example 2: Concall Focus
**Input:**
- stock_symbol: "INFY"
- analysis_focus: "concall"

**Expected Behavior:**
Agent reads both concall transcripts in full, extracts all guidance numbers, compares quarter-over-quarter, assesses management tone with evidence, and highlights key changes.

### Example 3: Comparative Analysis
**Input:**
- stock_symbol: "QPOWER"
- compare_with: "HARIOMPIPE"

**Expected Behavior:**
Agent runs full analysis on both stocks, then provides a comparative view on valuation, growth trajectory, management quality, and risk profile.

## Troubleshooting

### No Data Found
If DynamoDB/S3 returns empty results:
- Run the Step Functions pipeline first: POST to /analyze endpoint
- Check if the stock is in the portfolio: GET /stocks

### Concall Text Too Short
If concall text is less than 1000 chars:
- The PDF extraction may have failed
- Check the original PDF URL in the ConcallHistory table
- Try re-running the pipeline

### Stale Data
If analysis date doesn't match today:
- The pipeline may not have run today
- Trigger a manual execution via the /analyze API
