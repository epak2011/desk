# Analyze company snapshot

`research.company_snapshot` in `GET /v1/decisions/{ticker}` is a short, business-only summary. It never reads or changes the trading decision. `research.company_overview` is unchanged for older clients.

## Sources

- **What it does:** the generated `what_it_does`, otherwise the leading sentences of the provider's `long_business_summary`. The full provider text is in `full_description`.
- **Moat and competition:** an optional `company_snapshot` block that Claude returns inside the existing fast research call (`pm_view.get_decision_dossier(fast=True)`). The model is told to return null when unsure.
- **Older reports** without that block: a verbatim excerpt from the saved quality rationale, drivers, risks, thesis or PM narrative, marked `research_excerpt`. Moat excerpts must name an advantage of the company itself. Competition excerpts must name a rival. Otherwise the field is empty.
- **Fundamentals:** provider values in their stored units (growth as a fraction; debt/equity and margins as percentages).

Generated fields appear only for current Claude research. Stale, missing or rules-only research keeps provider facts only. Funds and crypto get no moat or competitors.

## Cost and safety

No extra model call is made and saved reports are not regenerated early. The block adds roughly 300-550 input tokens and 200-300 output tokens per report. At Claude Haiku 4.5 list prices ($1 / $5 per million tokens) that is about $0.002 per report, or under $0.50 a month at the default limit of six reports a day. Set `RESEARCH_COMPANY_SNAPSHOT=0` on the worker to turn generation off.

The block is optional: missing or invalid fields never trigger a repair, fields with chart or timing language are dropped, an identity-guard hit drops only the block, and a truncated reply is repaired without it. Token limits are unchanged.
