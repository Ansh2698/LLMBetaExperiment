# Extensible Prompt System

## How It Works

The analyzer Lambda reads `_config.json` to discover active prompts, loads each prompt JSON from S3, fills the template with collected stock data, and calls the configured Bedrock model. After all prompts complete, the synthesizer aggregates results into a final alert.

## Adding a New Analysis Prompt

1. Create a new JSON file in this directory (e.g., `my_analysis.json`)
2. Follow this structure:

```json
{
  "id": "my_analysis",
  "name": "My Analysis",
  "description": "What this analysis does",
  "model": "anthropic.claude-3-sonnet-20240229-v1:0",
  "input_requires": ["price_data", "announcements"],
  "prompt_template": "Your prompt with {stock_symbol} and other placeholders...",
  "output_schema": {
    "alert_level": "green|yellow|red",
    "summary": "string",
    "details": "string"
  }
}
```

3. Add `"my_analysis"` to the `active_prompts` array in `_config.json`
4. Run `make deploy`

## Available Placeholders

- `{stock_symbol}` — NSE symbol (e.g., RELIANCE)
- `{company_name}` — Full company name
- `{sector}` — Company sector
- `{current_price}`, `{dma_200}`, `{rsi}`, `{volume_avg}`, `{volume_today}` — Technical data
- `{announcements}` — Recent corporate announcements
- `{latest_concall}`, `{previous_concall}` — Concall transcripts
- `{latest_quarter}`, `{previous_quarter}` — Quarter labels

## Model Options

- `anthropic.claude-3-sonnet-20240229-v1:0` — Deep reasoning (default)
- `amazon.nova-micro-v1:0` — Lighter/cheaper tasks
