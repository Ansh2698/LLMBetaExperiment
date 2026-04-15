# StockMaster Context

## Architecture
- **Backend:** Python Lambda functions on AWS
- **Infrastructure:** CDK (TypeScript), deployed to account 680135733316 (us-east-1)
- **Data Pipeline:** Step Functions with per-stock parallel execution (maxConcurrency=10)
- **AI Models:** Bedrock — Claude 3 Sonnet (concall, announcements, policy, synthesizer), Nova Micro (technical)
- **Storage:** DynamoDB (3 tables) + S3

## DynamoDB Tables
- **StockMaster-Portfolio** — PK: USER#default, SK: STOCK#{symbol}
- **StockMaster-AnalysisResults** — PK: STOCK#{symbol}, SK: DATE#{YYYY-MM-DD}
- **StockMaster-ConcallHistory** — PK: STOCK#{symbol}, SK: CONCALL#{date}#{label}

## S3 Bucket
Bucket: stockmasterstack-databuckete3889a50-n8mtadqdqrub
- concalls/{symbol}/{date}_{latest|previous}.txt — Full concall transcripts
- announcements/{symbol}/{date}.json — Scraped from screener.in
- prices/{symbol}/{date}.csv — 1-year price history from yfinance
- prompts/ — Bedrock prompt configs

## Analysis Pipeline
1. Orchestrator reads portfolio from DynamoDB
2. Per stock (parallel): 3 collectors run in parallel (price, announcement, concall)
3. Per stock: Analyzer runs 4 prompts + synthesizer against Bedrock
4. Results stored in AnalysisResults table

## Data Sources
- **Prices:** yfinance (NSE .NS suffix)
- **Announcements:** screener.in company page (recent tab, no login needed)
- **Concalls:** screener.in concalls section → BSE PDF links → pypdf text extraction
- **Analysis:** Bedrock models with prompts stored in S3

## API Endpoints
- GET /stocks — list portfolio
- POST /stocks — add stock
- DELETE /stocks/{symbol} — remove stock
- GET /analysis — all stocks latest analysis
- GET /analysis/{symbol} — single stock analysis
- POST /analyze — trigger Step Functions pipeline
- POST /upload — upload concall PDF manually

## Frontend
- React + TypeScript + Vite
- CloudFront: https://d3a7v496fuuwde.cloudfront.net
