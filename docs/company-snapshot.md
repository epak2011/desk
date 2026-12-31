# Analyze company snapshot

`research.company_snapshot` in `GET /v1/decisions/{ticker}` is a short, business-only summary. It never reads or changes the trading decision. `research.company_overview` is unchanged for older clients.

## Sources

- **What it does:** the generated `what_it_does`, otherwise a plainer restatement of the provider's `long_business_summary`. Fixed rules shorten the company name, replace legal phrasing such as "engages in the manufacture of", drop long country lists, and keep one supporting sentence. They add no facts. Funds, crypto and summaries the rules cannot parse keep the leading sentences. The full provider text is in `full_description`.
- **Moat and competition:** an optional `company_snapshot` block that Claude returns inside the existing fast research call (`pm_view.get_decision_dossier(fast=True)`). The model is told to return null when unsure.
- **Older reports** without that block: a verbatim excerpt from the saved quality rationale, drivers, risks, thesis or PM narrative, marked `research_excerpt`. Moat excerpts must name an advantage of the company itself, and the one that best explains why it exists wins. Competition excerpts must name a rival. Otherwise the field is empty.
- **Drivers and risks** are not repeated here. They stay in `research.drivers` and `research.risks`.
- **Fundamentals:** provider values in their stored units (growth as a fraction; debt/equity and margins as percentages).

Generated fields appear only for current Claude research. Stale, missing or rules-only research keeps provider facts only. Funds and crypto get no moat or competitors.

## When saved reports get generated content

A saved report gets the generated block at its next regular refresh. `worker.queue_stale_research_refresh` refreshes enabled watchlist tickers once a report is 7 days old, or sooner after a decision, earnings or fundamentals change or a 10% price move. At most `RESEARCH_DAILY_REPORT_LIMIT` reports (default 6) run per UTC day, so a watched ticker usually waits a few days and up to about a week, longer when more reports are due than the limit allows. Tickers outside the watchlist wait for a manual refresh.

## Cost and safety

No extra model call is made and saved reports are not regenerated early. The block adds roughly 300-600 input tokens and 150-220 output tokens per report. At Claude Haiku 4.5 list prices ($1 / $5 per million tokens) that is about $0.002 per report, or under $0.50 a month at the default limit of six reports a day. Set `RESEARCH_COMPANY_SNAPSHOT=0` on the worker to turn generation off.

The block is optional: missing or invalid fields never trigger a repair, fields with chart or timing language are dropped, an identity-guard hit drops only the block, and a truncated reply is repaired without it. Token limits are unchanged.

## Review safeguards

Current market-profile facts take precedence over older report metadata. The hosted worker uses growth fractions, while historical Streamlit reports sometimes stored percent points; unmarked legacy growth values are omitted rather than guessed. Company descriptions retain the provider's quantifiers and product/service categories. Named rival subjects, including coordinated name lists, cannot supply the requested company's moat.
