"""Concise company snapshot for the Analyze page.

Business context only. Nothing here reads or changes the trading decision.
Moat and competition come from the structured block generated with the
research report, or from a verbatim excerpt of an older report that
explicitly discusses them. When neither exists the field stays empty.
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping

TEXT_LIMIT = 320
DESCRIPTION_LIMIT = 300

# Chart and trade-timing language never belongs in the company snapshot.
CHART = re.compile(
    r"\b(?:rsi|ma ?(?:20|50|100|200)|(?:20|50|100|200)[- ]?(?:day|d) (?:ma|moving|average|avg)|moving averages?|"
    r"relative strength|technicals|technically|technical (?:setup|picture|breakdown|breakout|trend|weakness|strength)|"
    r"chart|breakout|overbought|oversold|downtrend|uptrend|stop[- ]loss|reward[- /]?(?:to[- ])?risk|risk/reward|"
    r"entry (?:point|price|trigger|timing|level)|(?:fresh|clean|forced) entry|share price|stock price|"
    r"hold[_ ]off|enter[_ ]now|1[-–]8 weeks?)\b|\{\{", re.I)
TIMING = re.compile(
    r"\b(?:rsi|ma ?(?:20|50|100|200)|(?:20|50|100|200)[- ]?(?:day|d)\b|moving average|relative strength|"
    r"technicals?|technically|chart|breakout|breakdown|pullback|overbought|oversold|downtrend|uptrend|"
    r"drawdown|stop[- ]loss|reward[- /]?(?:to[- ])?risk|risk/reward|reward:risk|entry|entries|re-entry|"
    r"setup|trigger|the tape|tape|conviction|forced (?:buy|entry)|position sizing|sizing|retest|"
    r"(?:light|low|weak|thin|current) volume|volume (?:is|at|confirmation)|on volume|x (?:20|avg)|"
    r"the stock|share price|stock price|price action|near[- ]term catalyst|catalyst|"
    r"hold[_ ]off|enter[_ ]now|accumulate|tactical|1[-–]8 weeks?)\b|\bRS\b|\{\{",
    re.I,
)
VALUATION = re.compile(r"\b(?:valuation|p/e|peg|ev/ebitda|multiples?|re-?rat\w*|re-?pric\w*|priced)\b", re.I)
PLACEHOLDER = re.compile(
    r"^(?:n/?a|none|null|unknown|unavailable|not (?:available|known|applicable|disclosed)|tbd|-+|—)\.?$", re.I)
PROMPT_ECHO = re.compile(r"\b(?:or null|max \d+ words|up to \d+ named|words max|one sentence|do not write|must explicitly)\b", re.I)

MOAT = re.compile(
    r"\b(?:moats?|switching costs?|network effects?|lock-in|locked-in|stickiness|sticky|"
    r"barriers? to entry|competitive advantages?|durable franchise|scale advantages?|cost advantages?|"
    r"installed base|patent protection)\b", re.I)
MOAT_REJECT = re.compile(
    r"\b(?:variant|bear|bearish|downside|if|whether|weaker|weak|narrower|narrow|lacks?|lacking|no|without|"
    r"unproven|erod\w*|erosion|threat\w*|risk|versus|vs|against|rivals?|competitors?|competition|"
    r"disadvantage\w*|insurmountable|could|would|may|might|must|needs? to|becom\w+|key to)\b", re.I)

_NAME = r"(?:[A-Z][\w&.'’-]*[A-Za-z0-9]|[A-Z]{2,})(?: [A-Z][\w&-]*)?"
COMPETITION = re.compile(
    r"(?i:compet(?:ition|itors?|itive (?:intensity|pressure|threat|risk|disadvantage\w*|durability)))"
    r"\s+(?i:from|with|by|vs\.?|versus|against|such as|including|like)\s+\(?" + _NAME
    + r"|(?i:competitors?|rivals?|alternative suppliers?|competing \w+)\s*\(\s*" + _NAME
    + r"|(?i:compet(?:es?|ing)|alternative to|share (?:against|to|from)|disadvantage\w* (?:vs\.?|versus|against))\s+"
      r"(?:(?i:with|against)\s+)?" + _NAME
    + r"|" + _NAME + r"(?:'s|’s)?\s+(?i:competition|competitors)\b"
    + r"|(?i:competitive (?:share loss|pressure|threat|risk)[^:;]{0,20})[:;]\s*" + _NAME
)
GENERIC_LEAD = re.compile(
    r"^(?:The|This|That|Increased|Increasing|Intense|Intensifying|Rising|Growing|Strong|Stronger|Stiff|Fierce|"
    r"Heightened|Elevated|Lower|Higher|Low|High|New|Global|Domestic|Foreign|Price|Pricing|Industry|Market|"
    r"AI|However|While|As|If|And|But|With|Without|Despite|Amid|Given|Less|More|No|Ongoing|Continued|"
    r"Structural|Direct|Indirect|Local|Regional|Chinese|US|U\.S|EU|European|Asian|Customer|Customers|"
    r"Hyperscaler|Hyperscalers|Enterprise|Cloud|Software|Hardware|Retail|Institutional|Competitive|"
    r"Near-term|Long-term|Sustained|Persistent|Escalating|Emerging|Potential|Limited|Reduced|Weak|Weaker)\b")

ABBREVIATIONS = ("inc", "corp", "co", "ltd", "plc", "l.p", "n.v", "s.a", "u.s", "u.k", "vs", "e.g", "i.e",
                 "no", "st", "mr", "dr", "jr", "sr", "approx", "etc", "bros", "intl")


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = re.sub(r"\s+", " ", value).strip()
    return cleaned or None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def asset_kind(ticker: str, facts: Mapping[str, Any]) -> str:
    quote = str(facts.get("quote_type") or "").lower()
    category = str(facts.get("asset_category") or "").lower()
    if quote == "cryptocurrency" or category == "crypto" or str(ticker or "").upper().endswith("-USD"):
        return "crypto"
    if quote in {"etf", "mutualfund", "index"} or category in {"etf", "fund", "mutualfund"}:
        return "fund"
    return "company"


def sentences(text: str) -> list[str]:
    """Split prose into sentences without breaking on Inc., U.S. or decimals."""
    parts, start = [], 0
    for match in re.finditer(r"[.!?][\"”’)]?\s+(?=[A-Z0-9\"“(])", text):
        head = text[start:match.start()]
        word = re.split(r"[\s(]", head)[-1].lower()
        if text[match.start()] == "." and (word in ABBREVIATIONS or re.fullmatch(r"[a-z]", word)):
            continue
        parts.append(text[start:match.end()].strip())
        start = match.end()
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _finish(text: str) -> str:
    text = text.strip().rstrip(",;:—–- ").strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?…" else text + "."


def _clip(text: str, limit: int = TEXT_LIMIT) -> str:
    """Shorten at a clause or word boundary; never adds words."""
    text = text.strip()
    if len(text) <= limit:
        return text
    window = text[:limit]
    cut = max(window.rfind("; "), window.rfind(" — "), window.rfind("—"))
    if cut >= limit * 0.5:
        return _finish(window[:cut])
    cut = window.rfind(", ")
    if cut < limit * 0.6:
        cut = window.rfind(" ")
    window = window[:cut if cut > 0 else limit].rstrip(",;: ")
    if window.count("(") > window.count(")"):
        window = window[:window.rfind("(")].rstrip(",;: ")
    return window + "…"


def short_description(summary: Any) -> str | None:
    """Leading sentences of a provider business summary."""
    text = _text(summary)
    if not text:
        return None
    text = re.sub(r",? together with its subsidiaries,?", "", text, flags=re.I)
    parts = sentences(text)
    if not parts:
        return None
    # The trailing list of countries in provider summaries crowds out the business itself.
    first = re.sub(
        r",? in (?:the )?[A-Z][^;()]*?(?:,? and (?:internationally|elsewhere|other international markets|other countries))\.$",
        ".", parts[0])
    first = re.sub(r",? in (?:the )?(?:Americas|North America|United States), [^;()]+\.$", ".", first)
    first = re.sub(r" internationally\.$", ".", first)
    chosen = first
    for part in parts[1:3]:
        if re.search(r"\b(?:was (?:founded|incorporated|formed)|is (?:headquartered|based) in)\b", part):
            break
        if len(chosen) + 1 + len(part) > DESCRIPTION_LIMIT:
            if len(chosen) < 120:
                chosen = f"{chosen} {_clip(part, DESCRIPTION_LIMIT - len(chosen))}"
            break
        chosen = f"{chosen} {part}"
    return _clip(chosen, DESCRIPTION_LIMIT + 60)


def clean_generated(value: Any, limit: int = TEXT_LIMIT) -> str | None:
    """Accept one generated field only when it is real, business-only prose."""
    text = _text(value)
    if not text or PLACEHOLDER.match(text) or PROMPT_ECHO.search(text) or CHART.search(text):
        return None
    return _clip(text, limit)


def clean_competitors(value: Any, own_names: tuple[str, ...] = ()) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    own = {name.lower() for name in own_names if name}
    names: list[str] = []
    for item in value:
        name = _text(item)
        if not name or len(name) > 60 or PLACEHOLDER.match(name) or PROMPT_ECHO.search(name):
            continue
        if name.lower() in own or name.lower() in {n.lower() for n in names}:
            continue
        names.append(name)
    return names[:5]


def generated_block(value: Any, own_names: tuple[str, ...] = ()) -> dict[str, Any]:
    """Validate the optional structured block returned with a research report."""
    block = _map(value)
    cleaned = {
        "what_it_does": clean_generated(block.get("what_it_does")),
        "moat": clean_generated(block.get("moat")),
        "competitors": clean_competitors(block.get("competitors"), own_names),
        "competition": clean_generated(block.get("competition")),
        "key_driver": clean_generated(block.get("key_driver")),
        "key_risk": clean_generated(block.get("key_risk")),
    }
    return cleaned if any(cleaned.values()) else {}


def _own_tokens(ticker: str, company_name: str | None) -> set[str]:
    tokens = {str(ticker or "").lower()}
    for word in re.findall(r"[A-Za-z][\w&-]+", company_name or ""):
        if word.lower() not in {"the", "inc", "corp", "corporation", "co", "ltd", "limited", "plc", "holdings",
                                "group", "company", "technologies", "technology", "global", "international"}:
            tokens.add(word.lower())
    return tokens | {"company", "firm", "business"}


def _foreign_owner(clause: str, own: set[str]) -> bool:
    """True when the clause credits the advantage to another named company."""
    match = MOAT.search(clause)
    head = clause[:match.start()] if match else clause
    for owner in re.findall(r"\b([A-Z][\w&-]+)(?:'s|’s)\b", head):
        if owner.lower() not in own:
            return True
    return False


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in re.split(r";\s+|,?\s+but\s+|;\s*however,?\s+", text) if part and part.strip()]


MISSING_NOTE = re.compile(r"\b(?:unavailable|not disclosed|undisclosed|not available|no confirmed|no public)\b", re.I)


def _business_only(text: str) -> bool:
    return not TIMING.search(re.sub(r"(?i)barriers? to entry", "", text)) and not VALUATION.search(text)


def moat_excerpt(sources: list[str], own: set[str]) -> str | None:
    for source in sources:
        for sentence in sentences(source):
            if not MOAT.search(sentence):
                continue
            for clause in _clauses(sentence):
                if not MOAT.search(clause) or not _business_only(clause):
                    continue
                if MOAT_REJECT.search(clause) or _foreign_owner(clause, own):
                    continue
                if re.match(r"(?i)\(\d\)|(?:and|or|which|while|as|so|then)\b", clause) or len(clause) > TEXT_LIMIT:
                    continue
                return _finish(clause)
    return None


def _names_rival(text: str, own: set[str]) -> bool:
    for match in COMPETITION.finditer(text):
        found = match.group(0)
        names = re.findall(r"\b[A-Z][\w&-]+", found)
        names = [n for n in names if not re.match(r"(?i)compet|rival|alternative|share|disadvantage", n)]
        if any(n.lower() not in own and not GENERIC_LEAD.match(n) for n in names):
            return True
    return False


def competition_excerpt(sources: list[str], own: set[str]) -> str | None:
    best = None
    for source in sources:
        for sentence in sentences(source):
            clauses = _clauses(sentence)
            for index, clause in enumerate(clauses):
                if not _names_rival(clause, own) or not _business_only(clause):
                    continue
                if re.match(r"(?i)\(\d\)|(?:if|and|or|which|while)\b", clause) or re.search(
                        r"\b(?:variant|debate|bear case|bull case)\b", clause, re.I):
                    continue
                # A bare "Label: detail" heading needs the detail that follows it.
                excerpt = clause
                if len(clause) < 70 and index + 1 < len(clauses) and _business_only(clauses[index + 1]):
                    joined = f"{clause}; {clauses[index + 1]}"
                    if joined in sentence and len(joined) <= TEXT_LIMIT:
                        excerpt = joined
                if len(excerpt) > TEXT_LIMIT:
                    continue
                excerpt = _finish(re.sub(r"^(?:However|Also|Additionally|Meanwhile),\s+", "", excerpt))
                if best is None or (len(best) < 60 and len(excerpt) > len(best)):
                    best = excerpt
                if len(best) >= 60:
                    return best
    return best


def point_excerpt(items: Any, used: tuple[str | None, ...] = ()) -> str | None:
    """First business driver or risk, trimmed to its leading clause."""
    fallback = None
    for item in items if isinstance(items, (list, tuple)) else []:
        text = _text(item)
        if not text:
            continue
        clauses = [c.strip() for c in re.split(r";\s+", text)]
        lead = clauses[0]
        if len(lead) < 60 and len(clauses) > 1 and _business_only(clauses[1]) and not MISSING_NOTE.search(clauses[1]):
            lead = f"{lead}; {clauses[1]}"
        if TIMING.search(lead) or MISSING_NOTE.search(lead):
            continue
        if any(u and (lead[:40].lower() in u.lower() or u[:40].lower() in lead.lower()) for u in used):
            continue
        if VALUATION.search(lead):
            fallback = fallback or _finish(_clip(lead, 220))
            continue
        return _finish(_clip(lead, 220))
    return fallback


FUNDAMENTALS = ("revenue_growth", "earnings_growth", "forward_pe", "trailing_pe", "peg", "ev_ebitda",
                "debt_to_equity", "gross_margins", "operating_margins", "profit_margins")


def build(ticker: str, *, facts: Mapping[str, Any], research: Mapping[str, Any],
          generated: Any = None, allowed: bool = False) -> dict[str, Any]:
    """Assemble the public snapshot. Generated content requires `allowed`."""
    facts, research = _map(facts), _map(research)
    kind = asset_kind(ticker, facts)
    name = _text(facts.get("company_name")) or _text(research.get("company_name"))
    summary = _text(facts.get("long_business_summary"))
    block = generated_block(generated, (str(ticker or ""), name or "")) if allowed else {}

    quality = _map(research.get("quality")) if allowed else {}
    deep = _map(research.get("deep_dive")) if allowed else {}
    drivers = [t for t in map(_text, research.get("drivers") or []) if t] if allowed else []
    risks = [t for t in map(_text, research.get("risks") or []) if t] if allowed else []
    rationale = _text(quality.get("rationale"))
    business = _text(deep.get("business"))
    narrative = _text(research.get("pm_narrative")) if allowed else None
    thesis = _text(research.get("thesis")) if allowed else None
    own = _own_tokens(ticker, name)

    what, what_source = block.get("what_it_does"), "research"
    if not what:
        what, what_source = short_description(summary), "provider"
    if not what and business:
        what, what_source = short_description(business), "research"
        if what and CHART.search(what):
            what = None
    if not what:
        what_source = None

    moat = competition = moat_source = competition_source = None
    competitors: list[str] = []
    if allowed and kind == "company":
        if block:
            moat, competitors, competition = block["moat"], block["competitors"], block["competition"]
            moat_source = "research" if moat else None
            competition_source = "research" if competitors or competition else None
        else:
            moat = moat_excerpt([s for s in (rationale, business, *drivers, narrative) if s], own)
            competition = competition_excerpt([s for s in (*risks, *drivers, thesis, rationale, narrative) if s], own)
            moat_source = "research_excerpt" if moat else None
            competition_source = "research_excerpt" if competition else None

    key_driver = key_risk = None
    if allowed:
        key_driver = block.get("key_driver") or point_excerpt(drivers, (moat, competition))
        key_risk = block.get("key_risk") or point_excerpt(risks, (moat, competition))

    fundamentals = {}
    if kind != "crypto":
        for key in FUNDAMENTALS:
            value = _number(facts.get(key))
            if value is not None:
                fundamentals[key] = value

    status = research.get("status")
    return {
        "kind": kind,
        "what_it_does": what,
        "what_it_does_source": what_source,
        "full_description": summary,
        "moat": moat,
        "moat_source": moat_source,
        "competitors": competitors,
        "competition": competition,
        "competition_source": competition_source,
        "key_driver": key_driver,
        "key_risk": key_risk,
        "fundamentals": fundamentals,
        "research_status": "ready" if allowed else ("stale" if status == "stale" else "unavailable"),
        "research_generated_at": research.get("generated_at") if allowed else None,
    }
