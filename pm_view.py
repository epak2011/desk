"""Portfolio Manager view — two-layer model.

Layer 1 — Snapshot: thesis, drivers, risks, valuation. Always visible.
Layer 2 — Deep dive: expanded thesis, variant perception, catalysts,
  risk scenarios, valuation context, what-must-be-true, what-would-change-my-mind.
  Revealed on demand.

The dossier uses one call; its independent second opinion uses a separate stateless
request without the rule recommendation to avoid anchoring.
"""

import json
import os
import re
from research_reliability import growth_percent_label
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, datetime, timezone

# These were pinned to claude-sonnet-4-6 / claude-haiku-4-5-20251001, both of
# which Anthropic has since deprecated. Every PM-memo and dossier call was
# failing with a 400 invalid_request_error as a result, and because that
# error doesn't say "not found" it slipped past _is_model_not_found below —
# so the fallback chain was never tried and every ticker silently fell back
# to the rule-only snapshot. Default to the current model line; keep the old
# ids as a last-resort tail in case this account still has transitional
# access to them.
CLAUDE_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()
CLAUDE_FAST_MODEL = os.environ.get(
    "ANTHROPIC_FAST_MODEL", "claude-haiku-5-5"
).strip()
CLAUDE_MODEL_FALLBACKS = [
    CLAUDE_MODEL,
    "claude-sonnet-5",
    "claude-sonnet-4-6",
    "claude-sonnet-4-5-20250929",
]
CLAUDE_FAST_MODEL_FALLBACKS = [
    CLAUDE_FAST_MODEL,
    "claude-haiku-4-5-20251001",
]
CLAUDE_PM_TIMEOUT_SECONDS = max(12, int(os.environ.get("CLAUDE_PM_TIMEOUT_SECONDS", "24")))
CLAUDE_DOSSIER_TIMEOUT_SECONDS = max(24, int(os.environ.get("CLAUDE_DOSSIER_TIMEOUT_SECONDS", "45")))


def _call_with_timeout(fn, timeout_seconds, label):
    """Run a blocking API call with a hard UI timeout."""
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(fn)
    try:
        return future.result(timeout=timeout_seconds)
    except FutureTimeout as exc:
        raise TimeoutError(f"{label} timed out after {timeout_seconds}s") from exc
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def _model_candidates(models=None):
    seen = set()
    for model in models or CLAUDE_MODEL_FALLBACKS:
        model = str(model or "").strip()
        if model and model not in seen:
            seen.add(model)
            yield model


def _is_model_not_found(exc):
    """True when the model itself is the problem, not the request content.

    Anthropic returns a 404 not_found_error for a model id that never
    existed, but a *deprecated* model id — the actual failure mode that
    silently broke every PM memo and dossier call here — comes back as a
    400 invalid_request_error whose message talks about the model without
    ever saying "not found". Catch that shape too so the fallback chain
    below actually gets a chance to run instead of raising on the first
    (possibly stale) candidate.
    """
    text = str(exc).lower()
    if "not_found_error" in text:
        return True
    if "model" not in text:
        return False
    return any(
        phrase in text
        for phrase in ("not found", "deprecat", "does not exist", "unknown model", "retired",
                       "not available", "not supported", "invalid model", "not a valid model")
    )


def _messages_create(client, **kwargs):
    """Use Haiku unless this call explicitly opts into Sonnet."""
    allow_sonnet = kwargs.pop("allow_sonnet", False)
    if not allow_sonnet:
        return _messages_create_fast(client, **kwargs)
    last_exc = None
    for model in _model_candidates():
        try:
            return client.messages.create(model=model, **kwargs)
        except Exception as exc:
            if _is_model_not_found(exc):
                last_exc = exc
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("No Claude model configured.")


def _messages_create_fast(client, **kwargs):
    """Create a Haiku-only message; never escalate a fast request to Sonnet."""
    last_exc = None
    for model in _model_candidates(CLAUDE_FAST_MODEL_FALLBACKS):
        if "haiku" not in model.lower():
            continue
        try:
            return client.messages.create(model=model, **kwargs)
        except Exception as exc:
            if _is_model_not_found(exc):
                last_exc = exc
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("No fast Claude model configured.")


def _parse_json_response(text):
    """Parse Claude JSON even if it adds fences or surrounding prose."""
    text = str(text or "").strip()
    if text.startswith("```"):
        parts = text.split("```")
        text = parts[1] if len(parts) > 1 else text
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return json.loads(text)


def _date_label(value):
    """Return a trustworthy UTC date label for prompt grounding."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            parsed = datetime.fromtimestamp(float(value), tz=timezone.utc)
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _dossier_contract_issues(payload, *, as_of=None):
    """Validate the public PM dossier before it can be persisted."""
    as_of = as_of or date.today()
    payload = payload if isinstance(payload, dict) else {}
    bullets = payload.get("bullets") if isinstance(payload.get("bullets"), dict) else {}
    quality = payload.get("quality") if isinstance(payload.get("quality"), dict) else {}
    tactical = payload.get("tactical_call") if isinstance(payload.get("tactical_call"), dict) else {}
    issues = []

    for key in ("dossier", "technical_narrative", "pm_narrative"):
        if not str(payload.get(key) or "").strip():
            issues.append(f"missing {key}")
    for key in ("thesis", "valuation", "timing_watchpoint"):
        if not str(bullets.get(key) or "").strip():
            issues.append(f"missing bullets.{key}")
    for key in ("drivers", "risks"):
        values = bullets.get(key)
        if not isinstance(values, list) or len([v for v in values if str(v or "").strip()]) != 3:
            issues.append(f"bullets.{key} must contain exactly 3 items")
    if not str(quality.get("tier") or "").strip() or not str(quality.get("rationale") or "").strip():
        issues.append("quality requires tier and rationale")
    if not str(tactical.get("action") or "").strip() or not str(tactical.get("reasoning") or "").strip():
        issues.append("tactical_call requires action and reasoning")

    timing = str(bullets.get("timing_watchpoint") or "")
    stale_years = sorted({
        int(year) for year in re.findall(r"\b(?:19|20)\d{2}\b", timing)
        if int(year) < as_of.year
    })
    if stale_years:
        issues.append(f"timing_watchpoint references past year(s): {', '.join(map(str, stale_years))}")
    return issues


# ─────────────────────────────────────────────────────────────────────
# Live-value substitution
# ─────────────────────────────────────────────────────────────────────
# Claude generates prose with placeholder tokens ({{price}}, {{rs}}, etc.)
# instead of hardcoded numbers. At render time, we substitute the live
# tactical engine output. This means narrative numbers stay current
# without regenerating the whole prose. Cost: zero per refresh.
#
# Tokens are defined in the dossier prompt (see the LIVE-VALUE TOKENS
# section). Add new tokens here and in the prompt simultaneously.
def substitute_live_values(text, tactical_output):
    """Replace {{token}} placeholders with current values from tactical engine.

    Args:
      text: prose string that may contain {{token}} placeholders
      tactical_output: dict from tactical.compute() with current price,
        RS, MA values, etc.

    Returns the prose with all known tokens substituted. Unknown tokens
    are left as-is so they're visible (and we can debug them).

    Free operation — no Claude call.
    """
    if not text or not tactical_output:
        return text or ""

    t = tactical_output
    price = t.get("price")
    ma50 = t.get("ma50")
    ma100 = t.get("ma100")
    ma200 = t.get("ma200")
    high_52w = t.get("high_52w")
    low_52w = t.get("low_52w")
    rs = t.get("rs")
    rsi = t.get("rsi14")

    def _pct_signed(curr, ref):
        if curr is None or ref is None or ref == 0:
            return None
        return (curr - ref) / ref * 100

    def _pct_unsigned(curr, ref):
        v = _pct_signed(curr, ref)
        return abs(v) if v is not None else None

    pct_ma50 = _pct_signed(price, ma50)
    pct_ma100 = _pct_signed(price, ma100)
    pct_ma200 = _pct_signed(price, ma200)
    pct_52w_high = _pct_unsigned(price, high_52w)
    pct_52w_low_v = _pct_signed(price, low_52w)  # signed for "x% above low"

    # Some fast watchlist/sidebar snapshots store already-computed percent
    # fields instead of the raw moving averages. Use those as a fallback so
    # cached Claude dissent notes do not leak {pct_ma200}/{rs} placeholders.
    def _fallback_pct(name, current):
        if current is not None:
            return current
        raw = t.get(name)
        try:
            return float(raw) if raw is not None else None
        except (TypeError, ValueError):
            return None

    pct_ma50 = _fallback_pct("pct_ma50", pct_ma50)
    pct_ma100 = _fallback_pct("pct_ma100", pct_ma100)
    pct_ma200 = _fallback_pct("pct_ma200", pct_ma200)
    pct_52w_high = _fallback_pct("pct_52w_high", pct_52w_high)
    pct_52w_low_v = _fallback_pct("pct_52w_low", pct_52w_low_v)

    # Build substitution map. Every value formatted to its display form.
    substitutions = {
        "price":         f"${price:,.2f}" if price is not None else "—",
        "pct_ma50":      f"{pct_ma50:+.1f}%" if pct_ma50 is not None else "—",
        "pct_ma100":     f"{pct_ma100:+.1f}%" if pct_ma100 is not None else "—",
        "pct_ma200":     f"{pct_ma200:+.1f}%" if pct_ma200 is not None else "—",
        "pct_52w_high":  f"{pct_52w_high:.1f}%" if pct_52w_high is not None else "—",
        "pct_52w_low":   f"{pct_52w_low_v:+.1f}%" if pct_52w_low_v is not None else "—",
        "rs":            f"{rs:.2f}" if rs is not None else "—",
        "rsi":           f"{int(rsi)}" if rsi is not None else "—",
    }

    # Substitute via regex — pattern matches {{token}} with optional
    # whitespace inside the braces (Claude is sometimes inconsistent).
    def _replacer(match):
        token = match.group(1).strip().lower()
        return substitutions.get(token, match.group(0))

    # Match both {{token}} and {token} — Claude sometimes generates single braces
    text = re.sub(r"\{\{\s*(\w+)\s*\}\}", _replacer, text)
    text = re.sub(r"\{(\w+)\}", _replacer, text)
    return text


def substitute_live_values_nested(value, tactical_output):
    """Resolve live-value tokens throughout a JSON-compatible structure."""
    if isinstance(value, str):
        return substitute_live_values(value, tactical_output)
    if isinstance(value, list):
        return [substitute_live_values_nested(item, tactical_output) for item in value]
    if isinstance(value, dict):
        return {
            key: substitute_live_values_nested(item, tactical_output)
            for key, item in value.items()
        }
    return value


# Static snapshot views for common tickers — used when no API key is set.
STATIC_SNAPSHOTS = {
    "NVDA": {
        "thesis": "Dominant compute platform for AI infrastructure. Multi-year revenue tailwind intact while data center capex expands.",
        "drivers": ["Hyperscaler and sovereign buildouts", "CUDA moat — real switching costs", "Blackwell driving the next cycle"],
        "risks": ["Further China export restrictions", "Customer concentration at the hyperscalers", "Custom silicon from Google, Amazon, Meta"],
        "valuation": "32× forward. Rich, but defensible if the growth rate holds.",
    },
    "META": {
        "thesis": "Margin expansion post the Year of Efficiency. Reels monetization closing the gap to Feed.",
        "drivers": ["Advertising revenue reaccelerating", "Cost discipline held through AI capex", "Better targeting from generative AI"],
        "risks": ["Reality Labs still burning cash", "Regulatory pressure in EU and US", "TikTok clawing back younger users"],
        "valuation": "22× forward. Fair for a mid-teens grower with best-in-class margins.",
    },
    "AAPL": {
        "thesis": "Installed base monetization via Services offsetting hardware maturity.",
        "drivers": ["Services margin expansion", "Installed base growing in emerging markets", "Apple Intelligence driving replacement"],
        "risks": ["China revenue exposure", "iPhone cycle elongating", "Antitrust on the App Store"],
        "valuation": "28× forward. Premium for a slow grower — sensitive to multiple compression.",
    },
    "MSFT": {
        "thesis": "Enterprise AI winner via Azure and Copilot. Multi-year seat monetization ahead across productivity.",
        "drivers": ["Azure AI revenue ramping", "Copilot attach across Office 365", "Pricing power on productivity suite"],
        "risks": ["OpenAI relationship economics", "AI capex digestion", "Commercial O365 saturation"],
        "valuation": "30× forward. Premium, but defensible given the moat.",
    },
    "TSLA": {
        "thesis": "Transitioning from EV manufacturer to AI/robotics platform. Bull case needs you to believe the latter.",
        "drivers": ["Energy storage growing rapidly", "FSD progress toward robotaxi", "Cost reduction on next-gen vehicles"],
        "risks": ["Auto demand soft, margins compressing", "Robotaxi timeline keeps slipping", "Distracted leadership"],
        "valuation": "Rich on auto metrics. Only justified if AI optionality delivers.",
    },
    "SATS": {
        "thesis": "EchoStar is no longer just a levered satellite/telecom asset; the active debate is whether its spectrum monetization and SpaceX equity exposure make it a liquid public proxy for Starlink/SpaceX direct-to-cell upside.",
        "drivers": ["SpaceX equity received in spectrum deals", "Starlink direct-to-cell commercial link", "Spectrum monetization de-risks balance sheet"],
        "risks": ["Deal closing and regulatory mechanics", "Legacy DISH/Hughes cash-flow drag", "SpaceX proxy premium can unwind quickly"],
        "valuation": "Valuation should be framed as a sum-of-parts: SpaceX stock value, remaining spectrum/telecom assets, net debt, and legacy operating burn.",
    },
    "RDW": {
        "thesis": "Redwire is a space infrastructure and defense technology company. The investment debate is whether national-security space demand, spacecraft components, and microgravity/in-space systems can scale into durable margins before funding and small-cap execution risk dilute the upside.",
        "drivers": ["National-security space demand", "Spacecraft components and mission systems", "Microgravity and in-space manufacturing optionality"],
        "risks": ["Lumpy government program timing", "Funding and margin execution risk", "Small-cap liquidity and dilution sensitivity"],
        "valuation": "Valuation depends on backlog conversion, revenue growth durability, and proof that space-infrastructure margins can scale.",
    },
}

# Keep the older name so existing imports don't break.
STATIC_VIEWS = STATIC_SNAPSHOTS


TICKER_RESEARCH_CONTEXT = {
    "NVDA": [
        "Frame NVDA as the AI infrastructure compute standard, not just a chip cycle. The debate is whether Blackwell/rack-scale systems and CUDA networking lock-in extend the cycle or whether hyperscaler capex/custom silicon compress margins and multiples.",
        "Separate long-term platform quality from entry timing; a great business can still be a bad fresh entry if the chart is extended.",
    ],
    "AVGO": [
        "Broadcom is a custom silicon plus infrastructure software compounder after VMware, not only a semiconductor beta. Discuss AI ASIC demand, VMware margin/cash extraction, debt paydown, and customer concentration risk.",
    ],
    "AMD": [
        "The bull case is MI-series accelerator share gain and CPU recovery; the bear case is that AMD remains a second-source AI supplier with weaker software lock-in versus NVDA. Do not write a generic semiconductor memo.",
    ],
    "MU": [
        "Micron is a memory-cycle and HBM pricing story. The PM read must discuss DRAM/NAND supply discipline, HBM mix, cycle timing, and the risk that low multiples can signal peak-cycle earnings.",
    ],
    "MRVL": [
        "Marvell is an AI networking/custom silicon and optical connectivity story. Separate true AI revenue durability from cyclical storage/networking recovery and valuation risk.",
    ],
    "COHR": [
        "Coherent is an optical components/datacenter interconnect recovery story with balance-sheet and execution risk. Discuss AI optical demand, telecom/industrial cyclicality, and whether margin recovery is real.",
    ],
    "CRDO": [
        "Credo is a high-beta AI connectivity/SerDes and active electrical cable story. Emphasize customer concentration, design-win durability, gross margin, and whether demand is structural or inventory-cycle driven.",
    ],
    "ANET": [
        "Arista is a cloud networking compounder tied to AI data-center scale-out. Discuss Ethernet AI fabrics, hyperscaler concentration, Cisco/white-box risk, and whether AI networking keeps growth above normal enterprise cycles.",
    ],
    "TER": [
        "Teradyne is a test-equipment cycle plus robotics optionality story. Discuss semiconductor test recovery, AI/advanced packaging demand, auto/industrial cyclicality, and Universal Robots recovery.",
    ],
    "VRT": [
        "Vertiv is an AI data-center power/cooling infrastructure beneficiary. The debate is whether backlog and pricing power make it a durable compounder or whether it is a capex-cycle winner trading at peak expectations.",
    ],
    "PLTR": [
        "Palantir is an ontology/AIP operating-system story, not just government analytics. Discuss commercial AIP adoption, government durability, usage-to-revenue conversion, valuation, and whether it becomes core enterprise infrastructure.",
    ],
    "DASH": [
        "DoorDash is a local-commerce network and logistics platform, not merely food delivery. Discuss marketplace liquidity, international and grocery expansion, ad/commerce monetization, gig-worker regulation, and Uber Eats competition.",
    ],
    "COIN": [
        "Coinbase is operating leverage to crypto activity plus custody/staking/stablecoin/regulatory optionality. Separate crypto beta from the durable exchange/custody franchise and discuss regulatory and fee-compression risk.",
    ],
    "RKLB": [
        "Rocket Lab is a space infrastructure company, not only a small-launch provider. Discuss Neutron, spacecraft/components revenue, launch cadence, funding runway, and whether it can become a scaled alternative to SpaceX in selected missions.",
    ],
    "RDW": [
        "Redwire Corporation is a space infrastructure and defense technology company. It provides spacecraft components, mission systems, sensors/payloads, power/avionics, microgravity platforms, and in-space manufacturing/biotech infrastructure.",
        "Do NOT describe RDW as nuclear instrumentation, uranium, small modular reactors, radiation detection, or nuclear measurement. Those are wrong-company themes for RDW unless explicitly tied to space radiation effects, and even then the company thesis must remain space infrastructure.",
        "The PM debate is whether national-security space demand, spacecraft component backlog, microgravity/in-space systems, and commercial space infrastructure can scale into durable revenue and margins before dilution, contract lumpiness, and small-cap liquidity risk overwhelm the setup.",
    ],
    "ASTS": [
        "AST SpaceMobile is a direct-to-device cellular satellite special situation. Discuss satellite deployment cadence, carrier/MNO partnerships, spectrum/regulatory execution, funding needs, and whether technical validation converts into commercial service.",
    ],
    "SATS": [
        "EchoStar/SATS has become a SpaceX/Starlink-adjacent special situation, not a plain satellite TV or telecom comp.",
        "The key thesis is the sum-of-parts and proxy debate: SpaceX equity received or expected from spectrum transactions, cash proceeds/debt relief, Starlink Direct-to-Cell commercial linkage, and remaining DISH/Hughes/Boost operating assets.",
        "The PM narrative MUST discuss whether SATS is a credible liquid public proxy for pre-IPO SpaceX/Starlink exposure, and must separate that optionality from the legacy operating business.",
        "Do not present the SpaceX angle as a guaranteed IPO payoff. Frame it as optionality with deal-closing, valuation, liquidity, regulatory, tax, and proxy-premium unwind risk.",
    ],
    "IREN": [
        "IREN is not only bitcoin mining; it is a BTC mining plus AI/HPC power-infrastructure optionality story. Discuss power access, data-center conversion credibility, BTC price sensitivity, dilution/capex, and contract quality.",
    ],
    "VST": [
        "Vistra is a power-generation and load-growth story tied to electricity scarcity, nuclear/gas fleet value, and AI/data-center demand. Discuss power prices, capacity markets, hedging, leverage, and regulatory risk.",
    ],
    "NVO": [
        "Novo Nordisk is an obesity/GLP-1 category leader. Discuss Wegovy/Ozempic supply, pricing/reimbursement, competition from Lilly and next-gen incretins, and whether growth durability supports the multiple.",
    ],
    "SKM": [
        "SK Telecom is not just a defensive Korean telecom ADR; the key variant debate is whether its Anthropic equity exposure and AI data-center ambitions create hidden asset value relative to the market cap.",
        "Known context to verify and update with live research: SKT announced an additional $100M Anthropic investment in 2023 plus a telco-LLM partnership; analyst/news estimates have framed SKT's Anthropic ownership anywhere from roughly 0.1-0.7% depending on dilution assumptions, with some estimates putting the stake value around 3-20%+ of SKM market cap. Treat this as an estimated range, not a hard fact.",
        "The PM memo MUST explicitly include this math: estimated Anthropic stake value / SKM market cap. Use live market cap from the data context and live/analyst Anthropic valuation or stake estimates from research. If the inputs conflict, show the range and label confirmed vs estimated.",
        "Also discuss dilution uncertainty, foreign-ownership/ADR constraints, Korea discount, FX risk, governance/chaebol restructuring risk, and whether the core telecom dividend/cash flow supports downside.",
        "Treat the Anthropic stake as a hidden-asset/proxy thesis, not as guaranteed upside. Separate confirmed company disclosures from analyst estimates and retail narrative math.",
    ],
    "ZM": [
        "Zoom can screen as an Anthropic proxy because of prior strategic investment, but the operating debate is still core enterprise communications durability, AI monetization, cash balance, and growth reacceleration. Estimate any Anthropic stake value as % of market cap only if live research supports it.",
    ],
    "ICOP": [
        "Treat ICOP as an ETF/fund exposure, not an operating company. The thesis should focus on copper/critical metals cycle, China/global capex demand, mine supply constraints, holdings concentration, expense ratio, and ETF liquidity.",
    ],
    "CQQQ": [
        "Treat CQQQ as an ETF/fund exposure, not an operating company. Discuss China technology beta, policy/regulatory risk, ADR/geopolitical risk, holdings concentration, FX, and whether China internet sentiment is repairing.",
    ],
    "EWY": [
        "Treat EWY as an ETF/fund exposure, not an operating company. Discuss Korea equity beta, Samsung/SK Hynix memory cycle exposure, won/FX risk, China/export sensitivity, and fund concentration.",
    ],
    "BTC-USD": [
        "Treat BTC as a macro/liquidity and digital scarcity asset, not a company. Discuss ETF flows, real rates/liquidity, halving/supply dynamics, leverage/funding, and regulatory/custody risk.",
    ],
}

RESEARCH_CONTEXT_TICKERS = set(TICKER_RESEARCH_CONTEXT)


PM_IDENTITY_PROFILES = {
    "RDW": {
        "name": "Redwire Corporation",
        "description": "space infrastructure, spacecraft components, mission systems, and national-security space technology",
        "required": (
            "Redwire",
            "space infrastructure",
            "spacecraft",
            "mission systems",
            "national-security space",
            "microgravity",
            "in-space",
        ),
        "forbidden": (
            "nuclear instrumentation",
            "uranium",
            "small modular reactor",
            "small modular reactors",
            "smr buildout",
            "smr deployment",
            "radiation detection",
            "nuclear measurement",
            "nuclear security systems",
            "reactor deployment",
        ),
    },
    "RKLB": {
        "name": "Rocket Lab USA",
        "description": "space launch, spacecraft systems, Neutron, and space infrastructure",
        "required": ("Rocket Lab", "launch", "Neutron", "spacecraft", "space systems", "space infrastructure"),
        "forbidden": ("Rocket Mortgage", "mortgage lender", "home loan", "refinancing", "consumer mortgage"),
    },
    "DASH": {
        "name": "DoorDash, Inc.",
        "description": "local commerce, logistics marketplace, food/grocery delivery, ads, and international expansion",
        "required": ("DoorDash", "local commerce", "delivery", "marketplace", "grocery", "advertising"),
        "forbidden": ("privacy coin", "masternode", "Dash cryptocurrency", "digital cash protocol", "proof-of-work coin"),
    },
    "SATS": {
        "name": "EchoStar Corporation",
        "description": "satellite communications, spectrum monetization, DISH/Hughes assets, and SpaceX/Starlink optionality",
        "required": ("EchoStar", "DISH", "Hughes", "spectrum", "SpaceX", "Starlink", "satellite communications"),
        "forbidden": ("SATS Ltd", "Singapore airport", "ground handling", "air cargo", "aviation catering", "airport services"),
    },
    "NVO": {
        "name": "Novo Nordisk",
        "description": "GLP-1 obesity and diabetes medicines, Wegovy/Ozempic, and Lilly competition",
        "required": ("Novo Nordisk", "GLP-1", "Wegovy", "Ozempic", "obesity", "diabetes"),
        "forbidden": ("Novo Integrated Sciences", "medical devices distributor", "healthcare services roll-up"),
    },
    "ASTS": {
        "name": "AST SpaceMobile",
        "description": "direct-to-device cellular satellite broadband, MNO partnerships, and constellation execution",
        "required": ("AST SpaceMobile", "direct-to-device", "cellular satellite", "MNO", "constellation", "BlueBird"),
        "forbidden": ("AST Spacemobile is a telecom tower REIT", "asteroid mining", "space tourism operator"),
    },
    "COIN": {
        "name": "Coinbase Global",
        "description": "crypto exchange, custody, staking, stablecoin economics, and regulatory exposure",
        "required": ("Coinbase", "exchange", "custody", "staking", "stablecoin", "crypto"),
        "forbidden": ("coin-operated", "Coinstar", "numismatic", "minting collectibles"),
    },
    "PLTR": {
        "name": "Palantir Technologies",
        "description": "ontology/AIP enterprise software, government analytics, and commercial AI adoption",
        "required": ("Palantir", "AIP", "ontology", "government", "commercial AI", "software"),
        "forbidden": ("Paltalk", "video chat platform", "consumer messaging app"),
    },
    "SKM": {
        "name": "SK Telecom",
        "description": "Korean telecom cash flows, AI data centers, and Anthropic hidden-asset optionality",
        "required": ("SK Telecom", "Korea", "telecom", "Anthropic", "AI data center"),
        "forbidden": ("SK Materials", "specialty gas manufacturer", "semiconductor materials pure-play"),
    },
    "ICOP": {
        "name": "iShares Copper and Metals Mining ETF",
        "description": "ETF exposure to copper, mining equities, and critical metals",
        "required": ("ETF", "copper", "metals", "miners", "holdings"),
        "forbidden": ("software company", "single-company revenue", "CEO execution"),
    },
    "CQQQ": {
        "name": "Invesco China Technology ETF",
        "description": "ETF exposure to China technology equities, policy risk, and holdings concentration",
        "required": ("ETF", "China", "technology", "holdings", "policy"),
        "forbidden": ("single-company revenue", "CEO execution"),
    },
    "EWY": {
        "name": "iShares MSCI South Korea ETF",
        "description": "ETF exposure to South Korean equities, memory cycle, FX, and holdings concentration",
        "required": ("ETF", "South Korea", "Korea", "Samsung", "SK Hynix", "holdings"),
        "forbidden": ("single-company revenue", "CEO execution"),
    },
    "BTC-USD": {
        "name": "Bitcoin",
        "description": "crypto asset driven by liquidity, ETF flows, real rates, custody, and risk appetite",
        "required": ("Bitcoin", "BTC", "ETF flows", "liquidity", "real rates"),
        "forbidden": ("quarterly revenue growth", "earnings growth", "management guidance"),
    },
}


def _collect_pm_text(payload):
    """Flatten generated PM payload text so identity guards can inspect it."""
    parts = []

    def walk(value):
        if value is None:
            return
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                walk(item)
        else:
            parts.append(str(value))

    walk(payload)
    return " ".join(parts)


def pm_identity_mismatch(ticker, payload, company_name=None):
    """Return True when a generated/cached PM memo clearly describes the wrong company."""
    tkr = str(ticker or "").upper().strip()
    if not tkr:
        return False
    if isinstance(payload, dict):
        saved_ticker = payload.get("_ticker") or payload.get("ticker") or payload.get("symbol")
        if saved_ticker and str(saved_ticker).upper().strip() != tkr:
            return True
    text = _collect_pm_text(payload).lower()
    if not text:
        return False

    profile = PM_IDENTITY_PROFILES.get(tkr)
    if profile:
        forbidden_terms = tuple(str(term).lower() for term in profile.get("forbidden", ()))
        if any(term in text for term in forbidden_terms):
            return True

    return False


def _identity_guard_for(ticker, company_name=None):
    tkr = str(ticker or "").upper().strip()
    name = str(company_name or tkr).strip()
    profile = PM_IDENTITY_PROFILES.get(tkr)
    lines = [
        f"The ticker is {tkr} ({name}). Anchor the memo to this exact company/security.",
        "Do not infer the business from ticker letters alone or reuse a thesis from a different company.",
        "If company identity conflicts with a stale cached thesis, trust the ticker/company identity and rewrite the memo.",
    ]
    if profile:
        lines.extend([
            f"{tkr} is {profile['name']}: {profile['description']}.",
            "Required anchor themes: " + ", ".join(profile.get("required", ())) + ".",
            "Forbidden wrong-company themes: " + ", ".join(profile.get("forbidden", ())) + ".",
        ])
    return "\n".join(f"- {line}" for line in lines)


def _special_context_for(ticker):
    lines = TICKER_RESEARCH_CONTEXT.get((ticker or "").upper())
    if not lines:
        return """
GENERAL PM CONTEXT DISCIPLINE - mandatory:
- Before writing, identify the actual reason this ticker matters now: product cycle, capital structure, regulatory/event path, asset value, category leadership, hidden optionality, or ETF/factor exposure.
- Do not write a generic company summary. Name the dominant debate and the variant view in plain English.
- If a ticker has an obvious non-financial thesis hook that would matter to a real PM, include it even if it is not present in the tactical data.
- Quantify the memo when supplied data allows it: valuation multiples, growth rates, margins, backlog/book-to-bill, ownership, short interest, peer/history comparison, or event dates. If a multiple is not available, say so and use the best numeric anchor that is available.
- Include a 1-8 week timing hook: next earnings/guidance, investor day, customer/product/regulatory milestone, or the specific technical checkpoint that resolves the call. If no near-term catalyst is visible, say that.
- Drivers and risks must be ticker-specific. A bullet that could apply to the whole sector is not specific enough.
"""
    bullets = "\n".join(f"- {line}" for line in lines)
    return f"""
TICKER-SPECIFIC PM CONTEXT - mandatory to incorporate:
{bullets}
"""


def _empty_deep_dive(ticker):
    return {
        "expanded_thesis": None,
        "business": None,
        "variant_bull": None,
        "variant_bear": None,
        "variant_needs": None,
        "catalysts": [],
        "risk_scenarios": [],
        "valuation_context": None,
        "timing_watchpoint": None,
        "proof_points": [],
        "valuation_metrics": [],
        "must_be_true": [],
        "would_change_mind": [],
    }


def _generic_snapshot(ticker):
    return {
        "thesis": f"No generated PM thesis yet for {ticker}. Use Refresh PM memo to generate current PM research, drivers, risks, and valuation.",
        "drivers": ["Not yet analyzed"],
        "risks": ["Not yet analyzed"],
        "valuation": "Not yet analyzed",
    }


def _identity_guarded_dossier_payload(ticker, reason="identity guard rejected generated PM memo"):
    snap = STATIC_SNAPSHOTS.get(str(ticker or "").upper(), _generic_snapshot(ticker))
    return {
        "dossier": snap.get("thesis"),
        "technical_narrative": "",
        "pm_narrative": snap.get("thesis"),
        "bullets": {
            "thesis": snap.get("thesis"),
            "drivers": snap.get("drivers") or [],
            "risks": snap.get("risks") or [],
            "valuation": snap.get("valuation") or "",
        },
        "quality": snap.get("quality") or {},
        "tactical_call": {},
        "_source": f"static ({reason})",
    }


def _rule_backed_pm_snapshot(ticker, tactical_output=None, company_name=None, reason="Claude PM memo timed out"):
    """Always return a usable PM panel when Claude misses the UI timeout.

    This is deliberately compact and sourced from the rule engine / known
    ticker context. It prevents the PM column from falling back to a blank
    "no generated thesis" state after a failed API call.
    """
    t = tactical_output or {}
    action = str(t.get("action") or "watch").replace("_", " ").title()
    bias = str(t.get("bias") or t.get("raw_bias") or "unclear").replace("_", " ")
    state = str(t.get("state") or "unknown").replace("_", " ")
    price = t.get("price")
    rr = t.get("reward_risk")
    ma50 = t.get("ma50")
    ma200 = t.get("ma200")
    rs = t.get("rs")
    rsi = t.get("rsi14")
    vol = t.get("vol_ratio")
    setup_score = t.get("setup_score")
    trigger = t.get("trigger") or {}
    trigger_summary = trigger.get("summary") if isinstance(trigger, dict) else None
    levels = trigger.get("levels", {}) if isinstance(trigger, dict) else {}
    buy_above = levels.get("buy_above")
    receipt = t.get("decision_receipt") if isinstance(t.get("decision_receipt"), dict) else {}
    invalidation = receipt.get("invalidation") if isinstance(receipt.get("invalidation"), dict) else {}
    abort_below = levels.get("abort_below") or invalidation.get("price") or t.get("stop")

    name = company_name or ticker
    price_txt = f"${price:,.2f}" if isinstance(price, (int, float)) else "the current price"
    rr_txt = f"{rr:.2f}:1" if isinstance(rr, (int, float)) else "not available"
    score_txt = f"{setup_score:.1f}/10" if isinstance(setup_score, (int, float)) else "not scored"
    rs_txt = f"{rs:.2f}" if isinstance(rs, (int, float)) else "n/a"
    rsi_txt = f"{rsi:.0f}" if isinstance(rsi, (int, float)) else "n/a"
    vol_txt = f"{vol:.2f}x" if isinstance(vol, (int, float)) else "n/a"

    pct_50 = None
    pct_200 = None
    if isinstance(price, (int, float)) and isinstance(ma50, (int, float)) and ma50:
        pct_50 = (price - ma50) / ma50 * 100
    if isinstance(price, (int, float)) and isinstance(ma200, (int, float)) and ma200:
        pct_200 = (price - ma200) / ma200 * 100
    trend_bits = []
    if pct_50 is not None:
        trend_bits.append(f"{pct_50:+.1f}% vs 50-day")
    if pct_200 is not None:
        trend_bits.append(f"{pct_200:+.1f}% vs 200-day")
    trend_line = ", ".join(trend_bits) if trend_bits else f"{state} structure"

    if str(t.get("action") or "").lower() == "enter":
        thesis = (
            f"{name} screens as actionable on the rules at {price_txt}: {bias} setup, "
            f"{trend_line}, RS {rs_txt}, and volume {vol_txt}. PM underwriting still needs the business thesis, valuation, and event risk checked before sizing."
        )
    elif str(t.get("action") or "").lower() == "avoid":
        thesis = (
            f"{name} is not actionable for a fresh position: the rule engine flags {bias} with {trend_line}. "
            f"The PM read should stay defensive until price action or fundamentals repair enough to restore edge."
        )
    else:
        thesis = (
            f"{name} is a monitor/watch candidate rather than a forced trade: {bias} setup, {trend_line}, "
            f"RS {rs_txt}, RSI {rsi_txt}, and reward/risk {rr_txt}. The next decision depends on the trigger firing cleanly."
        )

    drivers = [
        f"Rule action: {action} with setup score {score_txt}",
        f"Technical context: {trend_line}; RS {rs_txt}; volume {vol_txt}",
    ]
    risks = [
        f"Reward/risk is {rr_txt}, so sizing depends on the next clean trigger",
        f"Invalidation: {f'below ${abort_below:,.2f}' if isinstance(abort_below, (int, float)) else 'not clearly defined'}",
        "Claude PM research did not complete, so this is a rules-backed snapshot rather than a full underwriting memo",
    ]
    valuation = (
        "Valuation requires a successful PM memo refresh; use this snapshot for trading context, not final long-term underwriting."
    )

    if trigger_summary:
        drivers[0] = f"Trigger path: {trigger_summary}"
    elif isinstance(buy_above, (int, float)):
        drivers[0] = f"Trigger path: buy above ${buy_above:,.2f}"

    return {
        # A tactical action is not a business-quality assessment.
        "quality": {},
        "thesis": thesis,
        "drivers": drivers,
        "risks": risks,
        "valuation": valuation,
        "deep_dive": _empty_deep_dive(ticker),
        # 80 chars used to cut off right before the useful part of an API
        # error (e.g. "Error code: 400 - {'type': 'error', 'error': {'type':
        # 'invalid_request_error', ..." with the actual message past char
        # 80). Wide enough now to actually diagnose the next failure from
        # research_reports.payload without needing provider-side logs.
        "_source": f"rules fallback ({str(reason)[:300]})",
    }


def _fetch_recent_news(client, ticker, company_name):
    """Web-search call to get recent PM-relevant research context.
    Handles the multi-turn tool-use loop that web_search requires.
    Returns a formatted block ready to inject into any prompt, or empty string."""
    # Keep the live app responsive. The PM prompt is already instructed to
    # surface off-statement / special-situation facts, and blocking every
    # refresh on web search made new tickers feel frozen.
    return ""
    name = company_name or ticker
    tools = [{"type": "web_search_20250305", "name": "web_search"}]
    identity = f"{ticker} {name}".strip()
    # Keep this deliberately short. The refresh button should improve the PM
    # memo, not trap the page in a research crawl.
    search_queries = [
        (
            f"US-listed {identity} stock investment thesis variant view bull case bear case "
            f"special situation strategic partnership acquisition hidden asset value proxy regulatory catalyst "
            f"key risks short interest customer concentration insider institutional ownership 2025 2026"
        ),
        (
            f"US-listed {identity} most recent earnings revenue EPS guidance margins backlog cash flow "
            f"analyst call transcript 2025 2026"
        ),
    ]
    all_results = []

    try:
        def _run_search(query_text):
            """Run one search query through the agentic loop, return text."""
            msgs = [{"role": "user", "content": query_text}]
            for _ in range(5):
                try:
                    resp = _call_with_timeout(
                        lambda: _messages_create(client,
                            max_tokens=800,
                            tools=tools,
                            messages=msgs,
                            betas=["web-search-2025-03-05"],
                        ),
                        12,
                        "Claude web search",
                    )
                except TypeError as err:
                    if "betas" not in str(err):
                        raise
                    resp = _call_with_timeout(
                        lambda: _messages_create(client,
                            max_tokens=800,
                            messages=msgs,
                        ),
                        12,
                        "Claude fallback search",
                    )
                text_parts = [b.text for b in resp.content if hasattr(b, "text") and b.text]
                if resp.stop_reason == "end_turn":
                    return " ".join(text_parts).strip()
                if resp.stop_reason == "tool_use":
                    msgs.append({"role": "assistant", "content": resp.content})
                    tool_results = []
                    for block in resp.content:
                        if block.type == "tool_use":
                            rc = getattr(block, "content", "") or ""
                            if isinstance(rc, list):
                                rc = " ".join(c.get("text","") if isinstance(c,dict) else str(c) for c in rc)
                            tool_results.append({"type":"tool_result","tool_use_id":block.id,"content":str(rc)})
                    msgs.append({"role": "user", "content": tool_results})
                else:
                    return " ".join(text_parts).strip()
            return ""

        for q in search_queries:
            result = _run_search(q)
            if result:
                all_results.append(result)

        if all_results:
            combined = "\n\n".join(all_results)
            return (
                f"\n\nLIVE RESEARCH CONTEXT (web search — more current than training data; "
                f"you MUST incorporate the PM-relevant facts, catalysts, risks, and variant-thesis angles found here):\n{combined}\n"
            )
    except Exception:
        pass
    return ""

def get_pm_view(ticker, tactical_output, api_key=None, company_name=None):
    """Return a dict with BOTH snapshot fields and deep_dive nested.

    Shape:
      {
        thesis, drivers[], risks[], valuation, timing_watchpoint,
        proof_points[], valuation_metrics[],        # snapshot (layer 1)
        deep_dive: {                                 # layer 2
          expanded_thesis, business,
          variant_bull, variant_bear, variant_needs,
          catalysts[], risk_scenarios[],
          valuation_context, timing_watchpoint,
          proof_points[], valuation_metrics[],
          must_be_true[], would_change_mind[],
        },
        _source: "claude" | "static" | ...
      }
    """
    ticker = ticker.upper()

    if not api_key:
        snap = STATIC_SNAPSHOTS.get(ticker, _generic_snapshot(ticker))
        return {**snap, "deep_dive": _empty_deep_dive(ticker), "_source": "static"}

    try:
        import time
        from anthropic import Anthropic

        client = Anthropic(api_key=api_key, timeout=45.0, max_retries=0)
        t = tactical_output or {}
        special_context = _special_context_for(ticker)
        identity_guard = _identity_guard_for(ticker, company_name)
        compact_prompt = f"""You are the PM sidebar in a trading workstation. Generate a FAST, specific portfolio-manager snapshot for {ticker}{' (' + company_name + ')' if company_name else ''}.

Return ONLY valid JSON. No markdown. Keep it concise enough to finish quickly.

Identity guard:
{identity_guard}

Ticker context:
{special_context}

Live rule-engine context:
- Rule action: {t.get('action', 'unknown')}
- Bias: {t.get('bias') or t.get('raw_bias') or 'unclear'}
- State: {t.get('state', 'unknown')}
- Price: {f"${t.get('price'):,.2f}" if isinstance(t.get('price'), (int, float)) else 'n/a'}
- Setup score: {f"{t.get('setup_score'):.1f}/10" if isinstance(t.get('setup_score'), (int, float)) else 'n/a'}
- Reward/risk: {f"{t.get('reward_risk'):.2f}:1" if isinstance(t.get('reward_risk'), (int, float)) else 'n/a'}
- 50d MA: {f"${t.get('ma50'):,.2f}" if isinstance(t.get('ma50'), (int, float)) else 'n/a'}
- 200d MA: {f"${t.get('ma200'):,.2f}" if isinstance(t.get('ma200'), (int, float)) else 'n/a'}
- RSI: {f"{t.get('rsi14'):.0f}" if isinstance(t.get('rsi14'), (int, float)) else 'n/a'}
- Relative strength vs SPY: {f"{t.get('rs'):.2f}" if isinstance(t.get('rs'), (int, float)) else 'n/a'}
- Volume vs 20d avg: {f"{t.get('vol_ratio'):.2f}x" if isinstance(t.get('vol_ratio'), (int, float)) else 'n/a'}

JSON shape:
{{
  "quality": {{
    "tier": "A | B | Speculative | Avoid",
    "rationale": "One sentence on long-term ownership quality, separate from entry timing."
  }},
  "thesis": "Two specific sentences. State the actual business/variant debate and the tactical implication.",
  "drivers": ["three short concrete company-specific drivers with numeric anchors when available"],
  "risks": ["three short concrete company-specific risks with numeric anchors when available"],
  "valuation": "One sentence with an actual valuation/growth/margin/cash-flow/peer-history anchor when available.",
  "timing_watchpoint": "One sentence on the next 1-8 week catalyst/checkpoint.",
  "proof_points": ["three ticker-specific proof points or explicit metric-unavailable notes"],
  "valuation_metrics": ["two to four valuation/growth/margin/backlog/peer-history anchors"],
  "deep_dive": {{
    "expanded_thesis": null,
    "business": null,
    "variant_bull": null,
    "variant_bear": null,
    "variant_needs": null,
    "catalysts": [],
    "risk_scenarios": [],
    "valuation_context": null,
    "timing_watchpoint": null,
    "proof_points": [],
    "valuation_metrics": [],
    "must_be_true": [],
    "would_change_mind": []
  }}
}}

Rules:
- Do not write generic company description.
- If the ticker-specific context names a hidden asset, proxy thesis, strategic partner, regulatory risk, ETF exposure, or product cycle, include it.
- Separate business quality from whether the rule action is Enter/Watch/Avoid.
- Use plain PM language. No placeholders."""

        try:
            message = _call_with_timeout(
                lambda: _messages_create_fast(client,
                    max_tokens=900,
                    temperature=0,
                    messages=[{"role": "user", "content": compact_prompt}],
                ),
                CLAUDE_PM_TIMEOUT_SECONDS,
                "Claude fast PM memo",
            )
            text = message.content[0].text.strip()
            parsed = _parse_json_response(text)
            if pm_identity_mismatch(ticker, parsed, company_name):
                snap = STATIC_SNAPSHOTS.get(ticker, _generic_snapshot(ticker))
                return {
                    **snap,
                    "deep_dive": _empty_deep_dive(ticker),
                    "_source": "static (identity guard rejected generated PM memo)",
                }
            parsed.setdefault("deep_dive", _empty_deep_dive(ticker))
            parsed["_source"] = "claude fast"
            return parsed
        except Exception as compact_exc:
            return _rule_backed_pm_snapshot(
                ticker,
                tactical_output=tactical_output,
                company_name=company_name,
                reason=compact_exc,
            )

        recent_news = _fetch_recent_news(client, ticker, company_name)
        prompt = f"""You are a senior portfolio manager at a long-biased hedge fund. Write a full investment note on {ticker}{' (' + company_name + ')' if company_name else ''}.

CRITICAL: The ticker {ticker} refers to the US-listed security "{company_name if company_name else ticker}" trading on US stock exchanges (NYSE/NASDAQ). Do NOT confuse it with any foreign company that may share the same ticker symbol on another exchange (e.g. a Singapore, London, or Hong Kong-listed company). If the yfinance name seems wrong, trust the US stock market context — {ticker} is a US-listed security. All analysis must be about the US-listed {ticker} only.{recent_news}
{special_context}
Current tactical state from the system (for context, not the focus):
- Directional bias: {t.get('bias') or 'unclear'}
- Action: {t.get('action', 'unknown')}
- Technical score: {t.get('setup_score', 0):.1f} / 10
- Projected reward/risk: {f"{t.get('reward_risk'):.2f}:1" if t.get('reward_risk') is not None else 'n/a'}

PM MEMO QUALITY BAR:
- Your job is judgment, not data transcription. Do not merely restate the tactical inputs.
- Every paragraph must answer one of these questions: why own it, why avoid it, why now, what is priced in, what would change the call.
- Separate business underwriting from trading timing. A great business can be a bad fresh entry; a broken chart can still be a real company.
- Avoid generic phrases like "strong fundamentals", "growth opportunity", "competitive landscape", or "execution risk" unless immediately tied to a specific mechanism.
- Use crisp investor language: moat, unit economics, revenue durability, margin structure, balance-sheet risk, multiple support, catalyst path.
- Research completeness test: before writing, identify the one or two critical facts a real PM would be embarrassed to miss. These may be strategic partnerships, pending transactions, hidden asset value, regulatory decisions, financing/dilution risk, customer concentration, product-cycle inflection, short interest, insider/institutional behavior, or ETF/factor exposure.
- If live research shows a special situation, proxy exposure, major partnership, litigation/regulatory overhang, acquisition, restructuring, balance-sheet event, or upcoming product cycle, it MUST appear in thesis, risks, and valuation context.
- Hidden asset math: if the thesis depends on a stake in another company, private-company exposure, venture holding, cash/investment portfolio, spectrum, real estate, patents, or other non-core asset, estimate value as a percentage of the current market cap whenever enough information exists. Show the range and state what is confirmed vs estimated.
- Never stop at "partnership" if ownership economics matter. For proxy trades, the PM note must answer: how big is the stake/exposure, what is it worth, what percent of the public company's market cap does that represent, what can dilute or trap the value, and what catalyst unlocks it.
- If you cannot verify a suspected critical fact from live research, say the thesis depends on an unverified market narrative rather than treating it as fact.

QUANTIFICATION + TIMING STANDARD:
- Valuation must include an actual supplied multiple, growth rate, margin, cash-flow, backlog/book-to-bill, peer, or history anchor when available. Never write only "priced for good news" without the number behind that claim.
- Drivers and risks must include company-specific proof points: segment, product, customer, geography, backlog, margin, growth, ownership, short interest, capital structure, or dated event.
- Include a 1-8 week timing hook. Use the next earnings/guidance date, investor day, product/customer/regulatory milestone, or decisive technical checkpoint. If no clear near-term catalyst exists, state that plainly.
- Keep the memo concise; improve specificity with numbers and dates, not extra prose.

Return ONLY JSON in exactly this shape. No preamble, no code fences.

{{
  "quality": {{
    "tier": "A | B | Speculative | Avoid",
    "rationale": "1 sentence. Long-term ownership quality, independent of the tactical entry."
  }},
  "thesis": "1-2 sentences. State the actual underwriting view and what the market may be mispricing.",
  "drivers": ["3 short items, no period at end; each tied to a ticker-specific mechanism or metric"],
  "risks": ["3 short items, no period at end; each tied to a ticker-specific failure mode or metric"],
  "valuation": "1 sentence with an actual valuation/growth/margin/cash-flow or peer/history anchor when available",
  "timing_watchpoint": "1 sentence: what to watch over the next 1-8 weeks and why it matters",
  "proof_points": ["3 ticker-specific numeric proof points or explicit metric-unavailable items"],
  "valuation_metrics": ["2-4 valuation/growth/margin/backlog/peer-history anchors; include 'metric unavailable' only if missing"],
  "deep_dive": {{
    "expanded_thesis": "4-6 sentences. Frame consensus, your variant view, what is priced in, timing, and what would prove the view wrong.",
    "business": "2-3 sentences on revenue model, key segments, margin structure, and durability of the franchise",
    "variant_bull": "1-2 sentences on the specific bull case that is NOT consensus",
    "variant_bear": "1-2 sentences on the specific bear case that is NOT consensus",
    "variant_needs": "1 sentence on what specifically has to happen for the variant to play out",
    "catalysts": ["3 time-bound catalysts over the next 1-2 quarters, each one line, concrete and dated when possible"],
    "risk_scenarios": ["3 specific failure modes, not generic risks. Each one line."],
    "valuation_context": "2-3 sentences comparing multiple to growth durability, peer/history context if known, and the earnings/cash-flow path required to defend today's price",
    "timing_watchpoint": "2-3 sentences on nearest 1-8 week event/checkpoint and how it changes the call",
    "proof_points": ["4 ticker-specific facts/metrics that anchor the memo"],
    "valuation_metrics": ["2-4 valuation/growth/margin/backlog/peer-history anchors; include 'metric unavailable' only if missing"],
    "must_be_true": ["3 things that must hold for the thesis to work. Each phrased as a specific measurable condition."],
    "would_change_mind": ["3 things that would invalidate the thesis. Each phrased as a specific observable trigger."]
  }}
}}

Voice: senior PM, confident, specific, opinionated. No hedging, no consultantese, no corporate-speak. Include both the upside case and the kill criteria; do not write a one-sided bull pitch. Write in complete sentences.
Return ONLY the JSON, nothing else."""

        for _attempt in range(2):
            try:
                message = _call_with_timeout(
                    lambda: _messages_create(client,
                        max_tokens=2400,
                        temperature=0,
                        messages=[{"role": "user", "content": prompt}],
                    ),
                    CLAUDE_PM_TIMEOUT_SECONDS,
                    "Claude PM note",
                )
                break
            except Exception as _e:
                if '429' in str(_e) and _attempt == 0:
                    time.sleep(8)
                    continue
                raise
        text = message.content[0].text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()
        parsed = _parse_json_response(text)
        if pm_identity_mismatch(ticker, parsed, company_name):
            snap = STATIC_SNAPSHOTS.get(ticker, _generic_snapshot(ticker))
            return {
                **snap,
                "deep_dive": _empty_deep_dive(ticker),
                "_source": "static (identity guard rejected generated PM memo)",
            }
        parsed["_source"] = "claude"
        return parsed
    except Exception as e:
        # Graceful fallback — static snapshot + empty deep dive
        snap = STATIC_SNAPSHOTS.get(ticker, _generic_snapshot(ticker))
        return {
            **snap,
            "deep_dive": _empty_deep_dive(ticker),
            "_source": f"static (claude call failed: {str(e)[:300]})",
        }


def _generate_independent_assessment(client, ticker, state, meta):
    import claude_assessment
    import hashlib
    from pathlib import Path
    inputs = claude_assessment.evidence(ticker, state, meta)
    try:
        message = _call_with_timeout(lambda: _messages_create(client,
            max_tokens=1800, temperature=0,
            messages=[{"role": "user", "content": claude_assessment.prompt(inputs)}]),
            CLAUDE_DOSSIER_TIMEOUT_SECONDS, "Independent Claude assessment")
        if getattr(message, "stop_reason", None) == "max_tokens":
            raise ValueError("Truncated assessment.")
        text = "\n".join(str(getattr(block, "text", "") or "") for block in message.content)
        parsed = _parse_json_response(text.strip())
        frozen = "".join(hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
                         for name in ("tactical.py", "date_aligned_rs.py", "missing_history.py", "position_policy.py", "decision_contract.py", "engine_candidates.py", "worker.py", "app.py"))
        return claude_assessment.freeze(parsed, inputs,
            model=str(getattr(message, "model", "") or CLAUDE_MODEL),
            rule_action=state.get("action"), rule_fingerprint=hashlib.sha256(frozen.encode()).hexdigest())
    except Exception:
        # Never relabel the legacy rule-constrained call as independent.
        return {"status": "unavailable", "version": claude_assessment.VERSION,
                "error_code": "independent_generation_failed"}


def _company_snapshot_prompt(ticker, meta, company_name=None):
    """Optional business-only block requested inside the same fast dossier call.

    Returns (schema_fragment, instructions) or empty strings when disabled or
    when there is too little identity evidence to describe the business.
    """
    import company_snapshot
    if os.environ.get("RESEARCH_COMPANY_SNAPSHOT", "1").strip().lower() in {"0", "false", "off", "no"}:
        return "", ""
    meta = meta if isinstance(meta, dict) else {}
    summary = " ".join(str(meta.get("long_business_summary") or "").split())[:1200]
    name = str(company_name or meta.get("company_name") or "").strip()
    known = str(ticker or "").upper() in TICKER_RESEARCH_CONTEXT or str(ticker or "").upper() in PM_IDENTITY_PROFILES
    if not summary and not known and (not name or name.upper() == str(ticker or "").upper()):
        return "", ""
    company = company_snapshot.asset_kind(ticker, meta) == "company"
    fields = ['"what_it_does": "max 30 words in plain everyday English: what it sells, to whom, and how it makes money"']
    if company:
        fields += [
            '"moat": "max 30 words explaining why this company\'s own durable competitive advantage exists, or say plainly it has no clear moat"',
            '"competitors": ["up to 4 named direct competitors"]',
            '"competition": "max 25 words on where competition is strongest"',
        ]
    else:
        fields = ['"what_it_does": "max 30 words: what this asset or fund holds or represents"']
    schema = ',\n  "company_snapshot": {\n    ' + ",\n    ".join(fields) + "\n  }"
    grounding = f"\nProvider business summary: {summary}" if summary else ""
    rules = f"""

company_snapshot is optional and describes only the business. Never mention price, chart, technicals, valuation multiples, entry timing, or the rule action there, and use no live-value tokens. Write what_it_does the way you would explain it to a smart friend, without jargon or corporate phrasing. Describe this company's own moat, never a rival's, and name the specific thing that creates it. Name only well-established direct competitors. If you are not confident about a field, return null (or [] for competitors); a null is better than a guess.{grounding}"""
    return schema, rules


def get_decision_dossier(ticker, t_state, modifiers, meta, pm_data,
                         api_key=None, company_name=None, fast=False):
    """Generate three pieces in one Claude call:
      - dossier: 4-6 sentence top-of-page brief
      - technical_narrative: 2-4 paragraph technical read
      - pm_narrative: 2-4 paragraph investment thesis prose

    Returns dict with all three fields plus _source. Returns None values
    when no API key; the UI hides the blocks in that case.
    """
    empty = {
        "dossier": None,
        "technical_narrative": None,
        "pm_narrative": None,
        "bullets": {},
        "quality": {},
        "tactical_call": {},
    }
    if not api_key:
        return {**empty, "_source": "unavailable"}

    try:
        import time
        from anthropic import Anthropic
        import json as _json
        client = Anthropic(api_key=api_key, timeout=45.0, max_retries=0)
        # Background reports reuse the primary analysis instead of paying for
        # a separate opinion on every refresh. Explicit full dossiers retain it.
        independent = ({"status": "unavailable", "error_code": "automatic_second_opinion_disabled"}
                       if fast else _generate_independent_assessment(client, ticker, t_state, meta))

        special_context = _special_context_for(ticker)
        identity_guard = _identity_guard_for(ticker, company_name)
        recent_news_block = ""

        bias = t_state.get("bias") or t_state.get("raw_bias") or "unclear"
        action = t_state.get("action", "unknown")
        trigger = t_state.get("trigger") or {}
        trig_summary = trigger.get("summary", "n/a") if trigger else "n/a"
        buy_above = trigger.get("levels", {}).get("buy_above") if trigger else None
        abort_below = trigger.get("levels", {}).get("abort_below") if trigger else None
        ma50_hist = t_state.get("ma50_history")
        regime = t_state.get("market_regime", "unknown")
        tech_ctx = t_state.get("technical_prompt_context") or {}
        td_daily = tech_ctx.get("td_daily") or {}
        td_weekly = tech_ctx.get("td_weekly") or {}

        history_line = ""
        if ma50_hist:
            history_line = (
                f"Tested the 50-day {ma50_hist['tests']} times over "
                f"~{ma50_hist['lookback_months']} months; held "
                f"{ma50_hist['held']}/{ma50_hist['tests']}, average "
                f"{ma50_hist['avg_bounce_pct']:+.1f}% over the next 20 days."
            )

        modifiers_block = "\n".join(f"- {m['text']}" for m in (modifiers or []))
        if not modifiers_block:
            modifiers_block = "- (none active)"

        thesis = (pm_data or {}).get("thesis", "")
        drivers = (pm_data or {}).get("drivers", [])
        risks = (pm_data or {}).get("risks", [])
        valuation = (pm_data or {}).get("valuation", "")

        if fast:
            from research_reliability import number_label
            as_of = date.today()
            confirmed_earnings = _date_label((meta or {}).get("earnings_date"))
            if confirmed_earnings and date.fromisoformat(confirmed_earnings) < as_of:
                confirmed_earnings = None
            earnings_days = (meta or {}).get("earnings_days")
            if not isinstance(earnings_days, (int, float)) or earnings_days < 0:
                earnings_days = None
            earnings_grounding = (
                f"Confirmed next earnings date: {confirmed_earnings}."
                if confirmed_earnings
                else "No confirmed future earnings date is available; do not invent one."
            )
            snapshot_schema, snapshot_rules = _company_snapshot_prompt(ticker, meta, company_name)
            fast_prompt = f"""You are a senior portfolio manager and trader. Refresh the on-page PM research for {ticker}{f' ({company_name})' if company_name else ''}.

Return ONLY valid JSON. No markdown.

TIME GROUNDING (mandatory): Today is {as_of.isoformat()}. {earnings_grounding}
- Never describe a past date, past quarter, or past earnings event as upcoming.
- The timing watchpoint must be in the next 1-8 weeks from today or explicitly say that no confirmed near-term company catalyst is available.
- Use the confirmed earnings date above when one is supplied; never substitute a date from model memory.

Identity guard:
{identity_guard}

Context:
- Rule action: {action.replace('_', ' ')}
- State: {t_state.get('state', 'unknown')}
- Bias: {bias}
- Price: {number_label(t_state.get('price'), prefix='$')}
- 50d MA: {number_label(t_state.get('ma50'), prefix='$')}; 200d MA: {number_label(t_state.get('ma200'), prefix='$')}
- RSI: {number_label(t_state.get('rsi14'), 0)}; RS vs SPY: {number_label(t_state.get('rs'))}; RS delta: {number_label(t_state.get('rs_delta'), 3)}
- Volume vs 20d avg: {number_label(t_state.get('vol_ratio'), suffix='x')}
- Reward/risk: {number_label(t_state.get('reward_risk'), suffix=':1')}
- Trigger: {trig_summary}; buy above {f'${buy_above:.2f}' if buy_above else 'n/a'}; invalidation {f'${abort_below:.2f}' if abort_below else 'n/a'}
- Sector: {(meta or {}).get('sector') or 'unknown'}; industry: {(meta or {}).get('industry') or 'unknown'}
- Market cap: {(meta or {}).get('market_cap') or 'unknown'}
- Earnings: {f'in {earnings_days} days' if confirmed_earnings and earnings_days is not None else 'no confirmed future date'}
- Forward P/E: {(meta or {}).get('forward_pe') or 'n/a'}; PEG: {(meta or {}).get('peg') or 'n/a'}; EV/EBITDA: {(meta or {}).get('ev_ebitda') or 'n/a'}
- Earnings growth: {growth_percent_label((meta or {}).get('earnings_growth'))}; Revenue growth: {growth_percent_label((meta or {}).get('revenue_growth'))}
- Existing thesis: {thesis or 'none'}
- Existing drivers: {', '.join(drivers) if drivers else 'none'}
- Existing risks: {', '.join(risks) if risks else 'none'}
{special_context}

Use live-value tokens in prose where current values appear: {{price}}, {{pct_ma50}}, {{pct_ma200}}, {{rs}}, {{rsi}}.

JSON shape:
{{
  "dossier": "3-4 sentence decision memo. Mention the rule action and what changes it.",
  "technical_narrative": "1-2 concise paragraphs on trend, momentum, RS, volume, and trigger.",
  "pm_narrative": "2 concise paragraphs on business thesis, variant view, valuation math, 1-8 week timing hook, and what would change your mind.",
  "bullets": {{
    "thesis": "1-2 sentences",
    "drivers": ["exactly 3 short company-specific drivers with numeric anchors or explicit metric-unavailable notes"],
    "risks": ["exactly 3 short company-specific risks with numeric anchors or explicit metric-unavailable notes"],
    "valuation": "1 sentence with actual valuation/growth/margin/cash-flow or peer/history anchor when available",
    "timing_watchpoint": "1 sentence on the next 1-8 week catalyst/checkpoint"
  }},
  "quality": {{
    "tier": "A | B | Speculative | Avoid",
    "rationale": "1-2 sentences"
  }},
  "tactical_call": {{
    "action": "ENTER | WATCH | HOLD_OFF | AVOID | ACCUMULATE",
    "confidence": "integer 1-10",
    "reasoning": "2 sentences",
    "trigger": "specific condition or null",
    "invalidation": "specific condition or null",
    "notes": "one sentence or empty"
  }}
}}

Be specific. Do not return placeholders. Every JSON field is required. Drivers and risks must each contain exactly 3 non-empty items. If the business has a special-situation angle, hidden asset, major strategic relationship, financing risk, customer concentration, or regulatory catalyst, include it."""
            base_prompt = fast_prompt
            if snapshot_schema:
                closing = '"notes": "one sentence or empty"\n  }'
                fast_prompt = fast_prompt.replace(closing, closing + snapshot_schema, 1) + snapshot_rules

            try:
                parsed = None
                prompt_for_attempt = fast_prompt
                for attempt in range(2):
                    message = _call_with_timeout(
                        lambda p=prompt_for_attempt: (_messages_create_fast if attempt == 0 else _messages_create)(client,
                            max_tokens=2600 if attempt == 0 else 3600,
                            temperature=0,
                            messages=[{"role": "user", "content": p}],
                        ),
                        min(CLAUDE_DOSSIER_TIMEOUT_SECONDS, 45),
                        "Claude fast PM refresh",
                    )
                    text = "\n".join(str(getattr(block, "text", "") or "")
                                     for block in message.content).strip()
                    # A valid-looking prefix of a truncated reply is not a
                    # completed report. Repair malformed/truncated JSON once,
                    # not just successfully parsed but incomplete schemas.
                    try:
                        if getattr(message, "stop_reason", None) == "max_tokens":
                            raise ValueError("research_response_truncated")
                        parsed = substitute_live_values_nested(_parse_json_response(text), t_state)
                        issues = _dossier_contract_issues(parsed, as_of=as_of)
                    except (ValueError, TypeError) as parse_error:
                        parsed = None
                        issues = ["research_response_truncated" if str(parse_error) == "research_response_truncated" else "research_invalid_json"]
                    if not issues:
                        break
                    if attempt == 1:
                        raise ValueError("Incomplete Claude dossier: " + "; ".join(issues))
                    # The optional snapshot must never cost a report: repair a
                    # truncated reply without it.
                    repair_base = base_prompt if "research_response_truncated" in issues else fast_prompt
                    prompt_for_attempt = f"""Original request, including the evidence and exact schema:
{repair_base}

Repair the JSON response below. Return ONLY one complete valid JSON object using that exact schema. Use only the supplied evidence; do not invent missing facts.

Today is {as_of.isoformat()}. {earnings_grounding}
Problems to correct:
- {chr(10).join(issues)}

Do not copy any past event into the timing watchpoint. Drivers and risks must each contain exactly 3 non-empty, company-specific items. Do not use placeholders.

Previous response:
{json.dumps(parsed, ensure_ascii=False) if parsed is not None else text[:16000]}"""
                import company_snapshot
                snapshot = company_snapshot.generated_block(
                    parsed.pop("company_snapshot", None), (str(ticker or ""), str(company_name or "")))
                if snapshot and pm_identity_mismatch(ticker, snapshot, company_name):
                    snapshot = {}
                if pm_identity_mismatch(ticker, parsed, company_name):
                    return _identity_guarded_dossier_payload(ticker)
                return {
                    **({"company_snapshot": snapshot} if snapshot else {}),
                    "dossier": parsed.get("dossier"),
                    "technical_narrative": parsed.get("technical_narrative"),
                    "pm_narrative": parsed.get("pm_narrative"),
                    "bullets": parsed.get("bullets") or {},
                    "quality": parsed.get("quality") or {},
                    "tactical_call": parsed.get("tactical_call") or {},
                    "independent_assessment": independent,
                    "_source": "claude · fast refresh",
                }
            except Exception as exc:
                failed = _rule_backed_pm_snapshot(
                    ticker,
                    tactical_output=t_state,
                    company_name=company_name,
                    reason=str(exc),
                )
                from research_reliability import failure_code
                failed["_generation_diagnostics"] = {
                    "exception_type": type(exc).__name__,
                    "error_code": failure_code(str(exc)),
                    "validation_issues": issues if "issues" in locals() else [],
                    "request_markers": [key for key in ("model", "temperature", "max_tokens", "thinking", "credit", "tool")
                                        if key in str(exc).lower()],
                }
                # Read only the provider's error-message field, never prompts,
                # response headers, credentials or the whole request object.
                body = getattr(exc, "body", None)
                error = body.get("error", body) if isinstance(body, dict) else {}
                provider_message = str(error.get("message") or "") if isinstance(error, dict) else ""
                provider_message = re.sub(r"sk-[A-Za-z0-9_-]+|Bearer\s+\S+|[A-Za-z0-9_-]{48,}", "[redacted]", provider_message)
                failed["_generation_diagnostics"]["provider_message"] = provider_message[:400]
                return failed

        prompt = f"""You are a senior portfolio manager and trader. Generate THREE pieces of analysis on {ticker}{f' ({company_name})' if company_name else ''}.

CRITICAL: The ticker {ticker} refers to the US-listed security "{company_name if company_name else ticker}" trading on US stock exchanges (NYSE/NASDAQ). Do NOT confuse it with any foreign company sharing the same ticker on another exchange. If the company name seems unfamiliar or foreign, use your knowledge of US-listed stocks to identify the correct company for ticker {ticker}. All analysis must be about the US-listed {ticker} only.{recent_news_block}
Identity guard:
{identity_guard}

{special_context}
DATA YOU HAVE:

Tactical state:
- Decision (rule engine): {action.replace('_', ' ')}
- Structural state: {t_state.get('state', 'TRENDING')}
- Bias: {bias}
- Setup score: {t_state.get('setup_score', 0):.1f}/10 (bias_score {t_state.get('bias_score', 0):+d}/±10)
- Price: ${t_state.get('price', 0):.2f}; 20-day MA ${t_state.get('ma20', 0):.2f}; 50-day MA ${t_state.get('ma50', 0):.2f}; 100-day MA ${t_state.get('ma100', 0):.2f}; 200-day MA ${t_state.get('ma200', 0):.2f}
- RSI: {t_state.get('rsi14', 50):.0f}; 52-week range position {t_state.get('pct_of_52w_range', 50):.0f}%
- Relative strength vs SPX: {t_state.get('rs', 1):.2f} (10d delta {t_state.get('rs_delta', 0):+.3f})
- ATR: {t_state.get('atr_pct', 0)*100:.2f}%; Volume vs 20d avg: {t_state.get('vol_ratio', 1):.2f}×
- Projected reward/risk to Target 1: {f"{t_state.get('reward_risk'):.2f}:1" if t_state.get('reward_risk') is not None else 'n/a'}
- Tech score 10d delta: {t_state.get('tech_delta', 0):+.1f}
- Structure quality: {t_state.get('structure_quality', 5):.1f}/10
- Accumulation eligible: {t_state.get('is_accumulation_eligible', False)}
- Trigger: {trig_summary}
- Buy above: {f'${buy_above:.2f}' if buy_above else 'n/a'}
- Invalidation below: {f'${abort_below:.2f}' if abort_below else 'n/a'}
- MA stack read: {tech_ctx.get('stack_read') or 'n/a'}
- MACD: {f"{tech_ctx.get('macd'):.2f} vs signal {tech_ctx.get('macd_signal'):.2f}, histogram {tech_ctx.get('macd_hist'):+.2f}" if tech_ctx.get('macd') is not None and tech_ctx.get('macd_signal') is not None and tech_ctx.get('macd_hist') is not None else 'n/a'}; MACD read: {tech_ctx.get('macd_read') or 'n/a'}
- TD daily setup: {td_daily.get('side', '—')} {td_daily.get('count', 0)}/9 · {td_daily.get('status', 'n/a')}
- TD weekly setup: {td_weekly.get('side', '—')} {td_weekly.get('count', 0)}/9 · {td_weekly.get('status', 'n/a')}
- Daily/weekly trend: daily {tech_ctx.get('stack_read') or 'n/a'}; weekly {tech_ctx.get('weekly_read') or 'n/a'}; weekly RSI {f"{tech_ctx.get('weekly_rsi'):.0f}" if tech_ctx.get('weekly_rsi') is not None else 'n/a'}
- 20-day alpha vs SPY: {f"{tech_ctx.get('bench_rs_20'):+.1f}%" if tech_ctx.get('bench_rs_20') is not None else 'n/a'}; 20-day realized vol: {f"{tech_ctx.get('realized_vol_20'):.1f}%" if tech_ctx.get('realized_vol_20') is not None else 'n/a'}
- 20-day range: {f"${tech_ctx.get('low_20'):.2f}–${tech_ctx.get('high_20'):.2f}" if tech_ctx.get('low_20') is not None and tech_ctx.get('high_20') is not None else 'n/a'}

Context:
- Market regime (SPY): {regime}
- Sector: {(meta or {}).get('sector') or 'unknown'}
- Industry: {(meta or {}).get('industry') or 'unknown'}
- Market cap: {(meta or {}).get('market_cap') or 'unknown'}
- Earnings: {f'in {meta.get("earnings_days")} days' if meta and meta.get('earnings_days') is not None else 'no near-term'}
- Forward P/E: {(meta or {}).get('forward_pe') or 'n/a'}, PEG: {(meta or {}).get('peg') or 'n/a'}, EV/EBITDA: {(meta or {}).get('ev_ebitda') or 'n/a'}
- Earnings growth YoY: {growth_percent_label((meta or {}).get('earnings_growth'))}, Revenue growth: {growth_percent_label((meta or {}).get('revenue_growth'))}
- Debt/equity: {(meta or {}).get('debt_to_equity') or 'n/a'}%
- Analyst consensus: {(meta or {}).get('analyst_rec') or 'n/a'}, target ${(meta or {}).get('analyst_target') or 'n/a'}

Historical:
{history_line if history_line else 'No useful 50-day test history.'}

Decision modifiers:
{modifiers_block}

Existing PM thesis snapshot:
{thesis or 'No thesis on file.'}
Drivers: {', '.join(drivers) if drivers else 'n/a'}
Risks: {', '.join(risks) if risks else 'n/a'}
Valuation: {valuation or 'n/a'}

DELIVERABLES — return ONLY a JSON object with these six keys:

{{
  "dossier": "...",
  "technical_narrative": "...",
  "pm_narrative": "...",
  "bullets": {{
    "thesis": "...",
    "drivers": ["...", "...", "..."],
    "risks": ["...", "...", "..."],
    "valuation": "...",
    "timing_watchpoint": "Next 1-8 week checkpoint; no invented event dates"
  }},
  "quality": {{
    "tier": "A" | "B" | "Speculative" | "Avoid",
    "rationale": "1-2 sentences"
  }},
  "tactical_call": {{
    "action": "ENTER" | "WATCH" | "HOLD_OFF" | "AVOID" | "ACCUMULATE",
    "confidence": 1-10,
    "reasoning": "2-3 sentences",
    "trigger": "specific price/condition or null",
    "invalidation": "what breaks the setup or null",
    "notes": "optional nuance"
  }}
}}

Each field's content rules:

GLOBAL MEMO QUALITY RULES:
- Do not duplicate the same observation across dossier, technical_narrative, and pm_narrative. Each field has a distinct job.
- dossier = decision synthesis. technical_narrative = chart/tape evidence. pm_narrative = business underwriting and portfolio judgment.
- PM narrative must NOT be a second technical recap. Mention current price only when discussing valuation, sizing, or entry discipline.
- If the company is high quality but the entry is bad, say that plainly. If the setup is good but the business is speculative, say that plainly.
- Name the dominant debate in one sentence: "The debate is whether ___ or ___." Work that debate into pm_narrative.
- Include an explicit "what would change my mind" idea in pm_narrative paragraph 4, not only in bullets.
- Avoid generic filler: "monitor execution", "competitive pressures", "macro uncertainty", "growth potential" are banned unless made specific.
- Research completeness test: do not finalize until you have checked whether the ticker has a special-situation angle, strategic relationship, hidden asset/liability, regulatory catalyst, financing risk, customer concentration, product-cycle inflection, short-interest squeeze risk, or ETF/factor exposure. If any exists, incorporate it directly.
- The most important non-obvious fact should appear in the dossier and the PM narrative. Do not bury it in bullets.
- Prefer current live research over stale training knowledge. If live research conflicts with the existing PM thesis snapshot, trust the newer research and call out the change.
- Hidden asset / proxy math is mandatory when relevant: if live research identifies a private-company stake, strategic investment, spectrum asset, investment portfolio, cash pile, venture book, or other non-core asset, estimate the asset value as % of the company's market cap using available market cap from the data context. If ownership or valuation is uncertain, present a range and label it as estimated. This belongs in dossier, pm_narrative, and valuation.
- A memo that mentions a hidden asset or private stake without sizing it against market cap is incomplete. Include the math, even if it is a range.

LIVE-VALUE TOKENS (CRITICAL):
The dossier, technical_narrative, and pm_narrative are cached for up to 7 days, but PRICES MOVE DAILY. To keep narrative numbers current without regenerating the whole prose, you MUST use these literal token strings instead of hardcoding the values:

- {{price}}                — current price in dollars (e.g., "$192.34")
- {{pct_ma50}}             — % above/below 50-day MA, signed (e.g., "+4.2%" or "-3.1%")
- {{pct_ma200}}            — % above/below 200-day MA, signed
- {{pct_52w_high}}         — % below 52-week high, unsigned (e.g., "12.4%")
- {{pct_52w_low}}          — % above 52-week low, unsigned
- {{rs}}                   — relative strength vs SPY, two decimals (e.g., "0.81")
- {{rsi}}                  — RSI(14) value, integer (e.g., "47")

Examples of CORRECT usage:
- "DASH at {{price}} sits {{pct_ma200}} from its 200-day MA, with RS at {{rs}}..."
- "NVDA trading near {{price}} has pulled back {{pct_52w_high}} from highs..."
- "PLTR at {{price}} ({{pct_ma50}} from MA50) shows momentum..."

Examples of INCORRECT usage (DO NOT do this):
- "DASH at $171.97" — hardcoded; will be stale tomorrow
- "RS at 0.81" — hardcoded; should be "{{rs}}"
- "12% below MA200" — hardcoded; should be "{{pct_ma200}}"

Use tokens ONLY for the headline current values. Historical anchors ("rallied from $80 in March", "broke out above $150 in October") should remain as literal numbers — those refer to past events, not live state.

dossier: 4-6 sentences. Single paragraph. Top-of-page brief tying tactical + fundamental into one decision. Use {{price}} for the headline price. End with the action condition.

technical_narrative: 2-4 paragraphs (4 only if needed). Senior-trader voice. Use tokens for ALL current-state numbers. Walk through:
- Para 1: trend posture and chart setup. Where price ({{price}}) sits relative to 50d/200d ({{pct_ma50}}, {{pct_ma200}}), what the MA stack signals, recent price action character.
- Para 2: momentum + volume + relative strength as a connected read. RS at {{rs}}, RSI at {{rsi}}, MACD read, volume ratio, and 20-day alpha vs SPY. Say whether participation confirms or undercuts the move.
- Para 3: daily-vs-weekly confirmation and exhaustion risk. Explicitly mention TD daily/weekly setup counts when they are active, and explain whether the daily and weekly tapes agree or diverge.
- Para 4 (optional, if useful): historical pattern context, 20-day range, realized volatility, or how the broader regime ({regime} SPY) changes the risk/reward.

pm_narrative: 3-4 paragraphs. Senior PM voice. Do NOT recap MA50/MA200/RS/RSI unless directly tied to sizing or timing. Walk through:
- Para 1: business underwriting — what the business actually does, how it makes money, and why the moat/margin structure is or is not durable. Include one company-specific operating metric if supplied.
- Para 2: variant view — "The debate is whether ___ or ___." Explain consensus, the bull case requirement, the bear case requirement, which side currently has better evidence, and the ticker-specific proof point that would decide it.
- Para 3: valuation context — what's priced in at current multiples or the best available valuation/growth/margin/cash-flow anchor, how the math compares to growth/cash conversion, and the earnings path required to defend the stock from here. If multiples are unavailable, say that briefly.
- Para 4: portfolio implementation — fresh-entry posture, owned-position posture if different, sizing posture, dominant 1-8 week catalyst/checkpoint, dominant risk, and the concrete evidence that would change your mind.

bullets: compact summary that powers the right-hand snapshot panel. Used when the static template doesn't have a thesis for this ticker (DASH, PLTR, COIN, etc.). Rules:
- thesis: 1-2 sentences. Core investment rationale. Specific to this name, no boilerplate.
- drivers: exactly 3 items, each 4-10 words, no trailing period. Company-specific structural reasons this works; include a metric, customer, product, segment, margin, backlog, or adoption proof point when supplied.
- risks: exactly 3 items, each 4-10 words, no trailing period. Specific failure modes with a measurable signpost when supplied, not generic market risk.
- valuation: 1 sentence. Include an actual valuation/growth/margin/cash-flow or peer/history anchor when available; never say only "priced for good news."
- timing_watchpoint: 1 sentence. The next 1-8 week catalyst/checkpoint: earnings date, guidance print, investor day, customer/regulatory milestone, or decisive technical/fundamental proof point.
- Generate REAL content for any ticker — never placeholder text like "Not yet analyzed".

quality: Long-term ownership tier. INDEPENDENT of the tactical action and INDEPENDENT of current financial metrics. Quality is informational only; it does NOT change the tactical decision. Assess based on long-term industry leadership, moat durability, and structural opportunity — NOT on whether current revenue is positive, current P/E is reasonable, or current chart is clean.

Tiers:

- **A** — Durable category leader with structural moat: dominant market share + durable competitive advantage (network effects, scale, brand, regulatory moat, switching costs) + secular tailwind. Examples: NVDA, MSFT, META in the AI era; COST in retail; V/MA in payments. Worth owning and accumulating at proper setups.

- **B** — Real business with real moat but with timing, cyclicality, or execution risk that makes ownership conditional. Examples: NFLX through password-sharing transition; TSLA at extreme multiple but real EV/AI leadership; quality cyclicals at the wrong point in cycle. Tactical + selective ownership.

- **Speculative** — Real long-term upside with binary or pre-revenue risk. NOT a disqualifier — this includes leaders in emerging categories (space economy, gene therapy, frontier AI). Examples: ASTS (orbital cellular leader, technical risk retiring), RKLB (small-launch leader), pre-profit category creators with credible moats. CRITICAL: only act on Speculative names with strong technical setups and clear momentum. Do NOT treat Speculative names as long-term accumulation candidates unless they are explicitly stabilized (basing pattern, RS turning, no new lows). Position-size accordingly — this tier requires cleaner setups than Quality A/B.

- **Avoid** — Genuinely broken business: declining moat, secular headwinds, melting ice cube. NOT just a name with a broken chart. Reserve this for businesses that probably shouldn't exist in their current form (distressed retail, dying media, obsolete hardware).

Critical: Pre-revenue is NOT Avoid. Negative earnings in a cyclical leader is NOT Avoid. High forward P/E is NOT Avoid. Ask: "Will this company still exist and be relevant in 10 years, and will it likely be a leader in its category?" If yes → A or B or Speculative. Reserve Avoid for the genuine melting-ice-cube cases.

rationale: 1-2 sentences. State the moat and category leadership specifically. Not boilerplate.

tactical_call: YOUR independent action call on a 1-8 week trading horizon. This is timing, not long-term ownership — Quality is informational, not a gate (with one specific exception below). The rule engine's decision is shown above for reference, but you must make your OWN call based on the underlying data. Where the rules and your judgment disagree, output your judgment — that's the whole point of having both. The downstream system will surface disagreements explicitly. Apply this decision framework strictly:

CORE PRINCIPLE — separate timing (action) from long-term quality (already given). Answer ONLY: "Is this a good entry or setup right now, on a 1-8 week horizon?"

HARD CONSTRAINTS (must follow; if your output conflicts with these, the constraints win):

AVOID if ALL of:
- price < ma200 (below long-term structure)
- relative_strength < 0.9 (tape rejecting)
- RS_delta < 0.01 (no improvement)
- tech_delta ≤ 0 (no momentum)
- accumulation_flag is false
(This matches the rules engine's strict 5-condition Avoid. Mirror it.)

ENTER only if ALL of:
- bullish bias (price above ma50 AND ma200, momentum positive)
- tech_score ≥ 8.5
- either the rule-engine action is ENTER, or the trigger has already fired / market entry is actionable now
- NOT extended (price within ~12% above MA50 AND within ~8% above MA100)
- projected reward/risk is at least ~1.2:1, or the invalidation is tight and obvious from the current level
- earnings are not within the next 7 calendar days

WATCH if:
- bullish bias but tech_score < 8.5 (waiting on confirmation), OR
- valid trigger exists and is approaching but not fired, OR
- bullish bias but extended → wait for pullback target
- clean setup but earnings are 3-7 days away → wait for post-print reset

HOLD_OFF (universal default for ambiguity) if:
- earnings are within 0-2 days for a fresh entry
- projected reward/risk is below ~1.0:1
- pullback in uptrend (above ma200, below ma50)
- transitioning structure (recovering, no clean confirmation)
- below ma200 but tape still loyal (RS ≥ 0.95)
- mixed signals where edge isn't clear

ACCUMULATE if:
- accumulation_flag is true AND quality is A or B
This is the ONLY case where quality affects action. Otherwise quality is informational.

INTERPRETATION RULES:

Trend vs Transition vs Broken — use the trend_state input directly:
- TRENDING: above MA50 and MA200, structure intact
- TRANSITION: conflicting signals (e.g. above MA50, below MA200) with momentum recovering — default HOLD_OFF unless very strong confluence
- BROKEN: below key MAs, weak RS, no structure

RS interpretation: RS > 1.0 = leadership; 0.9-1.0 = neutral; <0.9 = lagging. Improving RS (positive RS_delta) matters more than absolute level — a name with RS 0.92 and rs_delta +0.04 is repairing.

Extension: price >12% above MA50 AND >8% above MA100 → extended → do NOT ENTER → downgrade to WATCH with pullback target.

Triggers: prefer proximate, actionable levels. A reclaim of MA200 that's 35% away is NOT a trigger — it's a long-horizon target. The trigger must be reachable on a 1-8 week timeframe (typically within 10% of current price).

Reward/risk discipline: Do not recommend a trade just because direction is plausible. If the invalidation is too far from entry relative to Target 1, call it HOLD_OFF and explain that the entry is bad even if the stock is interesting.

Event discipline: Do not recommend a fresh ENTER immediately ahead of earnings. Earnings can gap through both trigger and stop; prefer WATCH for 3-7 days away and HOLD_OFF for 0-2 days away.

QUALITY USAGE — strictly limited:
- DO use quality to inform reasoning tone and risk framing
- DO use quality to gate the ACCUMULATE upgrade (A/B only)
- DO NOT upgrade non-accumulation AVOIDs to ENTER because of quality
- DO NOT downgrade clean ENTERs because of low quality
- Speculative quality + WATCH → "setup valid, size smaller" framing
- Quality A + HOLD_OFF → "wait for better entry" framing

CONFIDENCE SCALE (anchor your number to these):
- 1-3: I don't trust this — signals are mixed, low conviction
- 4-6: reasonable read but not high conviction — could go either way
- 7-9: clean setup, signals aligning
- 10: if this fails, my framework is wrong

OUTPUT for tactical_call:
- action: one of ENTER/WATCH/HOLD_OFF/AVOID/ACCUMULATE
- confidence: integer 1-10 anchored to scale above
- reasoning: 2-3 sentences focused on structure + RS + trigger + reward/risk/event risk. Reference specific numbers from inputs. Identify the dominant principle that drove the call.
- trigger: concrete price/condition (e.g. "Hold of $145 with volume confirmation") or null if no clear trigger
- invalidation: specific price level that breaks the setup, or null if action is HOLD_OFF/AVOID
- notes: optional one-line nuance, including sizing if Speculative or event risk is near

FINAL RULE: if uncertain or the setup is not clearly actionable with favorable risk/reward, default to WATCH when the trend is bullish and a concrete trigger exists; default to HOLD_OFF only when the setup lacks a near-term trigger or has unfavorable risk/reward. Do NOT force trades. Do NOT default to optimism. Your job is to identify clean setups without chasing bad entries.

Style across all three:
- Confident, opinionated, specific. No hedging, no consultantese.
- Reference exact prices, multiples, percentages. Numbers anchor every claim.
- Write like a memo, not a marketing brochure.
- For pm_narrative, do NOT just restate the thesis snippet above — extend it with judgment, framing, and specific reasoning.

Return ONLY the JSON object. No markdown fencing, no preamble, no commentary."""

        message = _call_with_timeout(
            lambda: _messages_create(client,
                    max_tokens=2400,
                temperature=0,
                messages=[{"role": "user", "content": prompt}],
            ),
            CLAUDE_DOSSIER_TIMEOUT_SECONDS,
            "Claude decision dossier",
        )
        text = message.content[0].text.strip()
        # Strip stray code fences if Claude adds them
        if text.startswith("```"):
            parts = text.split("```")
            text = parts[1] if len(parts) > 1 else text
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        parsed = _parse_json_response(text)
        if pm_identity_mismatch(ticker, parsed, company_name):
            return _identity_guarded_dossier_payload(ticker)
        return {
            "dossier": parsed.get("dossier"),
            "technical_narrative": parsed.get("technical_narrative"),
            "pm_narrative": parsed.get("pm_narrative"),
            "bullets": parsed.get("bullets") or {},
            "quality": parsed.get("quality") or {},
            "tactical_call": parsed.get("tactical_call") or {},
            "independent_assessment": independent,
            "_source": "claude",
        }

    except Exception as e:
        from research_reliability import failure_code
        return {**empty, "_source": f"error: {str(e)[:120]}",
                "_generation_diagnostics": {"exception_type": type(e).__name__,
                                            "error_code": failure_code(str(e))}}
