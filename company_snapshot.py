"""Concise company snapshot for the Analyze page.

Business context only. Nothing here reads or changes the trading decision.
Moat and competition come from the structured block generated with the
research report, or from a verbatim excerpt of an older report that
explicitly discusses them. When neither exists the field stays empty.
Drivers and risks are left to the research sections that already list them.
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
    r"disadvantage\w*|insurmountable|could|would|may|might|must|needs? to|becom\w+|key to|"
    r"declining|shrinking|fading|losing|lost|limited|questionable|uncertain|doubt\w*|debate|hinges? on|"
    r"depends? on|dependent on|potential|hopes?|aims?|seeks?|trying|attempts?|fails?|failed|not|isn't|cannot)\b", re.I)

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


_SUFFIX = r"(?:,?\s+(?:& Co\.?|and Company|Incorporated|Inc\.?|inc\.?|Corporation|Corp\.?|Company|Co\.?|Limited|Ltd\.?|L\.?L\.?C\.?|L\.P\.|plc|PLC|N\.V\.|S\.A\.|A/S|AG|SE|Holdings?|Group|Technologies|Technology|athletica|LLC))"
_LEGAL_END = re.compile(r"^(.{2,70}?(?:,?\s+(?:& Co\.?|and Company|Incorporated|Inc\.?|inc\.?|Corporation|Corp\.?|Company|Co\.?|Limited|Ltd\.?|LLC|L\.P\.|plc|PLC|N\.V\.|S\.A\.|AG|SE|A/S))+),?\s+(?=[a-z])")

_NOUN_VERBS = {
    "research": "develops", "development": "develops", "design": "designs", "engineering": "designs",
    "discovery": "develops", "manufacture": "makes", "manufacturing": "makes", "production": "makes",
    "marketing": "sells", "sale": "sells", "sales": "sells", "commercialization": "sells",
    "commercializing": "sells", "distribution": "distributes", "provision": "provides", "operation": "runs",
    "exploration": "explores for", "exploration and production": "explores for and produces",
    "generation": "generates", "transmission": "transmits", "ownership": "owns", "management": "manages",
    "acquisition": "acquires", "processing": "processes", "refining": "refines", "mining": "mines",
    "construction": "builds", "integration": None, "sustainment": None, "installation": "installs",
    "servicing": None, "testing": None, "packaging": None, "supply": "supplies", "leasing": "leases",
    "retail": "sells", "retailing": "sells", "wholesale": "sells", "import": None, "export": None,
}
_VERBS = {
    "designs": "designs", "develops": "develops", "discovers": "develops", "researches": "develops",
    "manufactures": "makes", "produces": "produces", "builds": "builds", "assembles": "makes", "makes": "makes",
    "sells": "sells", "markets": "sells", "retails": "sells", "distributes": "distributes",
    "supplies": "supplies", "provides": "provides", "offers": "offers", "delivers": "delivers",
    "commercializes": "sells", "owns": "owns", "operates": "runs", "leases": "leases",
    "franchises": "franchises", "generates": "generates", "transmits": None, "stores": None,
    "services": None, "supports": None, "maintains": None, "refurbishes": None, "tests": None,
    "packages": None, "processes": None, "installs": None, "engineers": "designs", "licenses": "licenses",
    "acquires": "acquires", "manages": "manages", "integrates": None, "deploys": None,
}
_PRIORITY = ["explores for and produces", "explores for", "generates", "mines", "refines", "makes", "builds",
             "produces", "processes", "owns", "runs", "develops", "designs", "acquires", "manages", "sells", "distributes",
             "supplies", "transmits", "provides", "offers", "delivers", "leases", "franchises", "licenses", "installs"]


def _pick_verbs(verbs: list[str]) -> str | None:
    found = [v for v in verbs if v]
    if not found:
        return None
    ranked = sorted(dict.fromkeys(found), key=_PRIORITY.index)
    first = ranked[0]
    if first in {"makes", "builds", "produces", "processes", "develops", "designs", "generates"} and \
            {"sells", "distributes", "supplies"} & set(ranked):
        return f"{first} and sells"
    if "franchises" in ranked and first in {"owns", "runs"}:
        return "runs and franchises"
    if first == "owns" and "runs" in ranked:
        return "owns and runs"
    if first == "owns" and len(ranked) > 1:
        return f"owns and {ranked[1]}"
    return first


def _short_name(name: str) -> str:
    name = re.sub(r"^The\s+", "", name.strip())
    while True:
        shorter = re.sub(_SUFFIX + r"$", "", name).strip(" ,")
        if shorter == name or len(shorter) < 2:
            return re.sub(r"\s+(?:&|and)$", "", name)
        name = shorter


def _split_subject(sentence: str, company_name: str | None) -> tuple[str, str] | None:
    dba = re.match(r"^.{2,60}?, doing business as ([^,]{2,50}),\s+", sentence)
    if dba:
        return dba.group(1), sentence[dba.end():]
    match = _LEGAL_END.match(sentence)
    if match:
        rest = sentence[match.end():]
        if re.match(r"(?:[a-z]+s|is|has|an?)\b", rest):
            return _short_name(match.group(1)), rest
    if company_name:
        base = re.sub(r"\s*\(The\)$", "", company_name).strip()
        for candidate in (base, _short_name(base)):
            if candidate and sentence.lower().startswith(candidate.lower() + " "):
                rest = sentence[len(candidate) + 1:]
                if re.match(r"(?:[a-z]+s|is|has)\b", rest):
                    return _short_name(sentence[:len(candidate)]), rest
    return None


_REGION = (r"(?:United States|U\.S\.|US|North America|South America|Latin America|Central America|Americas|"
           r"Europe|Asia[- ]Pacific|Asia|Middle East|Africa|Canada|Mexico|China|Mainland China|Greater China|"
           r"People's Republic of China|Japan|Taiwan|Korea|South Korea|India|Brazil|Australia|United Kingdom|"
           r"Germany|France|Israel|Ireland|Switzerland|Netherlands|Southeast Asia|Oceania|Caribbean|"
           r"Hong Kong|Singapore|Puerto Rico|New Zealand|Iceland|Vietnam|Malaysia|Thailand|Indonesia|Chile|Colombia|Italy|Spain|Sweden|Denmark|Norway|Finland|Argentina)")


def _drop_geography(sentence: str) -> str:
    """Remove a trailing list of several countries or regions."""
    body = sentence.rstrip(".")
    for match in re.finditer(r",?\s+(?:in|throughout|across)\s+(?:the\s+)?" + _REGION + r"\b", body):
        tail = body[match.end():]
        if not tail:
            continue
        listed = re.fullmatch(r"(?:(?:,\s*(?:and\s+)?|\s+and\s+)(?:the\s+)?(?:(?:rest of|other parts of|other)\s+(?:the\s+)?)?"
                              r"(?:[A-Z][\w.'’-]*(?:\s+(?:and\s+)?[A-Z][\w.'’-]*)*(?: countries)?|internationally|elsewhere|"
                              r"international markets|international locations|countries))+", tail)
        if listed:
            body = body[:match.start()]
            break
    body = re.sub(r",?\s+(?:worldwide|globally|internationally|around the world)$", "", body)
    return body.rstrip(" ,") + "."


def _plain_verbs(rest: str) -> str:
    match = re.match(r"(?:engages in|is engaged in|focuses on|is involved in)\s+(?:the\s+)?([a-z ,]+?)\s+of\s+", rest)
    if match:
        phrase = match.group(1)
        if phrase == "exploration and production":
            return "explores for and produces " + rest[match.end():]
        nouns = [n for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", phrase) if n]
        if nouns and all(n in _NOUN_VERBS for n in nouns):
            verb = _pick_verbs([_NOUN_VERBS[n] for n in nouns])
            if verb:
                return f"{verb} {rest[match.end():]}"
    match = re.match(r"engages in (?:the\s+)?(.+?) businesses\b", rest)
    if match:
        return f"runs {match.group(1)} businesses" + rest[match.end():]
    rest = re.sub(r"^operates as\s+", "is ", rest)
    rest = re.sub(r"^functions as\s+", "is ", rest)
    match = re.match(r"((?:[a-z]+s,\s*)+(?:and\s+)?[a-z]+s|[a-z]+s and [a-z]+s)\s+", rest)
    if match:
        verbs = [v for v in re.split(r",\s*(?:and\s+)?|\s+and\s+", match.group(1)) if v]
        if all(v in _VERBS for v in verbs):
            verb = _pick_verbs([_VERBS[v] for v in verbs])
            if verb:
                return f"{verb} {rest[match.end():]}"
    rest = re.sub(r"^manufactures\s+", "makes ", rest)
    return re.sub(r"^operates\s+(?!through|in\b|under)", "runs ", rest)


def _plain_words(text: str) -> str:
    text = re.sub(r"\b(?:a (?:broad |wide |diverse )?(?:range|variety|portfolio|suite) of)\s+", "", text)
    text = re.sub(r"\s+across various \w+ and \w+(?=\.|$)", "", text)
    text = re.sub(r"(?<!\bof )(?<!\bacross )\bvarious\s+", "", text)
    text = re.sub(r"\b(connects? [^,.]+?) together\b", r"\1", text)
    text = re.sub(r"\bsolution applications\b", "applications", text)
    text = re.sub(r"\bdata-driven,?\s+", "", text)
    text = re.sub(r"\bclient to cloud\b", "client-to-cloud", text)
    text = re.sub(r"\bdata center scale\b", "data-center-scale", text)
    text = re.sub(r"\bsoftware (?:products|solutions)\b", "software", text)
    text = re.sub(r"\bproducts(?: and|,) products\b", "products", text)
    text = re.sub(r"\b(?:human )?(?:bio)?pharmaceutical products\b", "medicines", text)
    text = re.sub(r"\bproducts in the (\w+) field\b", r"\1 products", text)
    text = re.sub(r"\bto assist in\b", "to help with", text)
    text = re.sub(r"\b(?:and related end products and services)\b", "products and services", text)
    text = re.sub(r"\bused in the fabrication of\b", "used to make", text)
    text = re.sub(r"\bTrademark (?=[A-Z])", "", text)
    text = re.sub(r"\band spanning\b", "spanning", text)
    text = re.sub(r"\bspanning the (.+?) to (?:the )?(.+?)(?=\.|$)", r"from the \1 to the \2", text)
    if "networking" in text:
        text = re.sub(r"\s+environments(?=\.|$)", " networks", text)
    return re.sub(r"^(runs|provides|offers) ((?:[a-z-]+ ){0,2}(?:platform|solution))\b",
                  lambda m: m.group(0) if re.match(r"(?:a|an|the|its)\b", m.group(2)) else f"{m.group(1)} a {m.group(2)}", text)


def _segments(sentence: str) -> list[str] | None:
    bare = re.match(r"(?:It|The company|The Company)\s+operates\s+through\s+([A-Z][^:;]*?)\.$", sentence)
    if bare and "segment" not in sentence and "," in bare.group(1):
        sentence = f"It operates through {bare.group(1)} segments."
    match = re.match(r"(?:It|The company|The Company)\s+operates\s+(?:in|through)\s+(?:the\s+)?"
                     r"(?:(?:\w+|the following)\s+(?:reportable\s+|operating\s+|business\s+)?segments?[:,]?\s*(.+?)|(.+?)\s+(?:reportable\s+|operating\s+|business\s+)?segments?)\.$",
                     sentence)
    if not match:
        return None
    body = match.group(1) or match.group(2)
    if re.search(r"\.\s+[A-Z][a-z]+\s+[a-z]", body) or len(body) > 220:
        return None
    body = re.sub(r"\s*\([^)]*\)", "", body)
    if ";" in body:
        items = re.split(r";\s*(?:and\s+)?", body)
        if len(items) == 2 and items[0].count(",") >= 2 and "," not in items[1]:
            items = re.split(r",\s*", items[0]) + items[1:]
    else:
        items = re.split(r",\s*(?:and\s+)?", body)
        if len(items) == 1 and body.count(" and ") > 1:
            items = body.rsplit(" and ", 1) if len(body.split(" and ")[0].split()) > 2 else body.split(" and ", 1)
        elif len(items) == 1:
            items = re.split(r"\s+and\s+", body)
        elif not re.search(r",\s*and\s+", body) and " and " in items[-1]:
            items = items[:-1] + items[-1].rsplit(" and ", 1)
    items = [re.sub(r"\s+Business Unit$", "", i).strip() for i in items]
    items = [i for i in items if i and not re.fullmatch(r"(?i)(?:all\s+)?others?(?: \w+)?|other \w+(?: \w+)?|corporate(?: and other)?", i)]
    if any(len(i) > 50 for i in items):
        return None
    return items if 2 <= len(items) <= 6 else None


def _join(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]}{',' if ' and ' in items[0] else ''} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


_LIST_LEAD = re.compile(r"((?:It|Its [\w' -]{2,40}?)\s+(?:also\s+)?(?:offers|provides|sells|runs|makes|develops|"
                        r"includes?|consists? of))\s+")
_GENERIC_ITEM = re.compile(r"(?i)(?:other |related )?(?:products|services|products and services|merchandise)")


def _trim_detail(sentence: str, limit: int = 160) -> str | None:
    """Keep the leading, self-contained part of a supporting sentence."""
    text = sentence.rstrip(".")
    text = re.sub(r"^(?:The company|The Company)\s+", "It ", text)
    text = re.sub(r"^The [cC]ompany's\s+", "Its ", text)
    if text.startswith("It "):
        text = "It " + _plain_verbs(text[3:])
    text = _plain_words(text)
    text = re.sub(r"^Its [\w -]*?(?:products|solutions) consists? of\b", "It offers", text)
    text = re.sub(r"\s+offered in combination with\s+(?:a set of\s+)?", " with ", text)
    # Stacked hyphenated modifiers ("a publish-subscribe state-sharing ...") are jargon.
    text = re.sub(r"\b(an?) (?:[a-z]+-[a-z]+ ){2,}(?=([a-z]))",
                  lambda m: ("an " if m.group(2) in "aeiou" else "a "), text)
    if len(text) <= limit and ";" not in text:
        return text + "."
    groups = re.split(r";\s*(?:and\s+)?", text)
    lead = _LIST_LEAD.match(groups[0])
    if lead and len(groups) >= 2:
        # Semicolon lists: keep the leading item of each group when they are short.
        heads = []
        for index, group in enumerate(groups[:3]):
            group = group[lead.end():] if index == 0 else group
            head = re.split(r",\s+(?:a|an|the|which|including|such as|that)\s+|\s+(?:including|such as|comprising|"
                            r"consisting of|that|which|to treat|for the treatment|under the|for)\s+", group)[0].strip()
            if not head or len(head) > 45 or "," in head or head.split()[0] in _VERBS or _GENERIC_ITEM.fullmatch(head):
                break
            heads.append(head)
        if len(heads) >= 2:
            out = f"{lead.group(1)} {_join(heads)}."
            if len(out) <= limit + 20:
                return out
    first = groups[0]
    if len(groups) > 1 and lead:
        # A long first group that is itself a list of categories.
        items = re.split(r",\s*(?:and\s+)?", first[lead.end():])
        if len(items) >= 4 and all(len(i) <= 35 and " " in i and not re.search(r"\b(?:of|under|for|through|including|such)\b", i)
                                   for i in items[:4]):
            return f"{lead.group(1)} {', '.join(items[:4])}, and more."
        return None
    if len(groups) > 1:
        return None
    for pattern in (r",?\s+as well as\s+", r",\s+(?:which|enabling|allowing|including|such as|comprising|comprised of|integrating)\s+",
                    r"\s+(?:comprising|including|consisting of|offered in combination with|through an?)\s+"):
        cut = re.split(pattern, first)[0]
        if 40 <= len(cut) <= limit and not re.search(r"\bto \w+ \w+$", cut):
            return cut.rstrip(",") + "."
        first = cut
    # Long comma list: keep the first few items.
    if lead:
        items = re.split(r",\s*(?:and\s+)?", first[lead.end():])
        if re.search(r"\b(?:of|under|for|through|that|which)\b", items[0]):
            return None
        kept = []
        for item in items[:3]:
            if len(item) > 40 or re.search(r"\b(?:and|or|for|with|to)$", item):
                break
            kept.append(item)
        if len(kept) >= 2 and len(items) > 3:
            return f"{lead.group(1)} {', '.join(kept)}, and more."
    return None


def _categories(parts: list[str]) -> str | None:
    """Collect product categories that open consecutive sentences."""
    found = []
    for part in parts[1:6]:
        match = re.match(r"(?:(?:In addition|Further|Additionally|Also),\s+)?(?:[Tt]he company|[Ii]t)\s+(?:also\s+)?"
                         r"(?:offers|provides)\s+([a-z][\w-]*(?: [\w-]+){0,3}?) (products|services|systems|equipment)"
                         r",?\s+(?:including|such as|which include|comprising)\b", part)
        if not match:
            break
        found.append((match.group(1), match.group(2)))
    if len(found) < 2 or len({noun for _, noun in found}) != 1:
        return None
    return f"It offers {_join([name for name, _ in found[:4]])} {found[0][1]}."


def _named_segments(parts: list[str]) -> list[str] | None:
    """Collect segment names from sentences like 'The Digital Media segment offers ...'."""
    names = []
    for part in parts:
        match = re.match(r"(?:The|Its|The company's|The Company’s)\s+([A-Z][\w&,'’ -]{1,50}?)\s+segment\s+[a-z]", part)
        if match and match.group(1) not in names:
            names.append(match.group(1))
    return names if 2 <= len(names) <= 6 else None


def _trim_lead(text: str, limit: int = 190) -> str:
    if len(text) <= limit:
        return text
    body = text.rstrip(".")
    for pattern in (r";\s", r",?\s+as well as\s+", r",\s+(?:including|such as|which|primarily)\s+", r"\s+(?:comprising|including)\s+"):
        cut = re.split(pattern, body)[0]
        if 60 <= len(cut) <= limit:
            return cut.rstrip(",") + "."
    return _clip(text, limit)


def plain_description(summary: Any, company_name: str | None = None) -> str | None:
    """Restate a provider summary in plainer words without adding facts."""
    text = _text(summary)
    if not text:
        return None
    text = re.sub(r",?\s+(?:together with|through|along with) its subsidiaries,?", "", text, flags=re.I)
    # "Sam's Club U.S. It operates" ends a sentence despite the abbreviation.
    parts = [piece for part in sentences(text)
             for piece in re.split(r"(?<=U\.S\.)\s+(?=(?:It|Its|The)\s)", part)]
    if not parts:
        return None
    first = _drop_geography(parts[0])
    split = _split_subject(first, company_name)
    if not split:
        return short_description(summary)
    name, rest = split
    appositive = re.match(r"(an?\s+[^,]{3,60}),\s+(.*)", rest)
    kind = None
    if appositive:
        kind, rest = appositive.group(1), appositive.group(2)
    rest = _plain_words(_plain_verbs(rest))
    if kind and len(rest) < 90 and re.fullmatch(
            r"(?:[a-z]+s(?: and [a-z]+s)?) (?:technology )?(?:products|systems|equipment|services)"
            r"(?:,? (?:and )?(?:products|systems|equipment|services))*(?: (?:for|to|in) [^,]+)?\.", rest):
        lead = f"{name} is {kind}."
    else:
        lead = _trim_lead(f"{name} {rest}")

    # Only the sentence right after the lead: later ones tend to describe side lines.
    following = parts[1] if len(parts) > 1 else ""
    if not following or re.search(r"\b(?:was (?:founded|incorporated|formed|formerly)|is (?:headquartered|based) in|formerly known)\b", following):
        return lead
    segments = _segments(following)
    if not segments and re.search(r"\bsegments?\b", following):
        segments = _named_segments(parts[1:])
        if not segments:
            return lead
    if segments:
        said = lead.lower()
        if all(item.lower() in said for item in segments):
            return lead
        return f"{lead} Its businesses include {_join(segments)}".rstrip(".") + "."
    detail = _categories(parts) or _trim_detail(_drop_geography(following))
    return f"{lead} {detail}" if detail else lead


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
    }
    if cleaned["moat"] and own_names:
        own = _own_tokens(own_names[0], own_names[1] if len(own_names)>1 else None)
        if _foreign_owner(cleaned["moat"], own):
            cleaned["moat"] = None
    return cleaned if any(cleaned.values()) else {}


def _own_tokens(ticker: str, company_name: str | None) -> set[str]:
    tokens = {str(ticker or "").lower()}
    for word in re.findall(r"[A-Za-z][\w&-]+", company_name or ""):
        if word.lower() not in {"the", "inc", "corp", "corporation", "co", "ltd", "limited", "plc", "holdings",
                                "group", "company", "technologies", "technology", "global", "international"}:
            tokens.add(word.lower())
    return tokens | {"company", "firm", "business"}


# A concrete source of advantage. Alone it is not a moat claim; it needs a protective effect.
MOAT_MECHANISM = re.compile(
    r"\b(?:proprietary|patented|patents|patent (?:portfolio|estate)|intellectual property|"
    r"exclusive (?:licen[sc]es?|rights|contracts?|access|agreements?|deals?)|regulatory (?:licen[sc]es?|approvals?|barriers?)|"
    r"(?:developer|software|app|partner|closed|integrated|walled) ecosystem|"
    r"(?:de facto|industry) standard|economies of scale|lowest[- ]cost|low[- ]cost (?:producer|position|structure|leader)|"
    r"cost leadership|brand (?:loyalty|equity|strength|recognition|power)|(?:strong|powerful|iconic|trusted) brands?|"
    r"duopoly|monopoly|oligopoly|sole[- ]source|only (?:supplier|provider|producer)|"
    r"(?:deeply )?embedded (?:in|into)|embed\w* [^,]{0,40}into|mission[- ]critical|entrenched|first[- ]mover)\b", re.I)
NAMED_ECOSYSTEM = re.compile(r"\b[A-Z][\w-]+ ecosystem\b")
MOAT_EFFECT = re.compile(
    r"\b(?:(?:reduc|limit|mitigat|protect|insulat|shield|defend|guard)\w*(?: \w+)? (?:against |from )?"
    r"(?:[\w-]+ ){0,3}?(?:commoditi[sz]ation|competition|churn|displacement|substitution|disruption|pricing pressure|price competition)|"
    r"(?:keeps?|locks?|holds?|retains?) (?:in )?(?:customers|users|developers|clients|merchants)|"
    r"(?:hard|difficult|costly|expensive) (?:for \w+ )?to (?:replicate|copy|replace|displace|switch|leave|match)|"
    r"(?:deters?|prevents?|blocks?|discourages?) (?:new )?(?:entrants|rivals|competitors|competition)|"
    r"(?:creates?|creating|gives?|giving|provides?|providing|supports?|supporting|sustains?|sustaining|underpins?|"
    r"drives?|driving|cements?|reinforces?|enables?) (?:[\w-]+ ){0,3}?(?:pricing power|defensib\w+|durab\w+|"
    r"differentiation|differentiat\w+|retention|barriers?|advantage|leadership|dominance|market share|premium pricing)|"
    r"differentiat\w+ (?:it|itself|the company)|sets? (?:it|the company) apart)\b", re.I)
# Phrases that describe protection working, removed before the rejection check.
MOAT_PROTECTIVE = re.compile(
    r"\b(?:reduc|limit|mitigat|lower|protect|insulat|shield|defend|guard|deter|prevent|block|discourag)\w*"
    r"(?: \w+)? (?:against |from )?(?:[\w-]+ ){0,3}?(?:commoditi[sz]ation|competition|competitors|rivals|entrants|"
    r"churn|displacement|substitution|disruption|pricing pressure)(?: risk| threat)?"
    r"(?: (?:vs\.?|versus|against|from|relative to) (?:[\w-]+ ){0,3}?(?:vendors|rivals|competitors|peers|players|entrants|alternatives|suppliers))?",
    re.I)
MOAT_CAUSE = re.compile(
    r"\b(?:because|due to|driven by|stems? from|stemming from|comes? from|coming from|derives? from|derived from|"
    r"rests? on|built on|built around|rooted in|anchored by|underpinned by|backed by|thanks to|based on|owing to|"
    r"once (?:customers|users|clients|its|the|a|an|developers|enterprises)|"
    r"(?:creat|generat|driv|build|cement|reinforc|giv|provid|form|establish)(?:e|es|s|ing|ed)? (?:[\w-]+ ){0,3}?"
    r"(?:moats?|switching costs?|network effects?|lock-in|stickiness|barriers?|advantages?)|"
    r"(?:moats?|advantages?|barriers? to entry|stickiness|lock-in|franchise) (?:from|through|via|in the form of)|"
    r"(?:makes?|making) (?:it )?(?:hard|difficult|costly|expensive))\b", re.I)
MOAT_OUTCOME = re.compile(
    r"\b(?:provid|support|sustain|protect|underpin|enabl|allow|ensur|secur|deliver|driv|creat|reduc|limit)"
    r"(?:e|es|s|ing|ed)?\b", re.I)
MOAT_GENERIC = re.compile(
    r"\b(?:high[- ]quality|best[- ]in[- ]class|compounder|tier[- ]?[ab]|[ab][- ]tier|tailwinds?|earnings growth|"
    r"revenue growth|secular|investment case|thesis)\b", re.I)


def _mechanism(text: str) -> bool:
    return bool(MOAT_MECHANISM.search(text) or NAMED_ECOSYSTEM.search(text))


def _foreign_owner(clause: str, own: set[str]) -> bool:
    """True when the clause credits the advantage to another named company."""
    match = MOAT.search(clause) or MOAT_MECHANISM.search(clause)
    head = clause[:match.start()] if match else clause
    for owner in re.findall(r"\b([A-Z][\w&-]+)(?:'s|’s)\b", head):
        if owner.lower() not in own:
            return True
    # A named subject need not be possessive: "Microsoft has a moat" still
    # describes Microsoft, even inside another company's saved research.
    body = re.sub(r"^[^:]{1,80}:\s+", "", clause)
    subject = re.match(r"^([A-Z][\w&-]+(?: [A-Z][\w&-]+){0,3})\s+(?:also\s+)?(?:has|have|enjoys?|benefits?|retains?|commands?|possesses?|creates?|maintains?|is|are)\b", body)
    if subject and not any(word.lower() in own for word in subject.group(1).split()):
        return True
    # Coordinated subjects such as "Visa and Mastercard enjoy ..." name no company of ours.
    pair = re.match(r"^([A-Z][\w&-]+(?: [A-Z][\w&-]+)*) and ([A-Z][\w&-]+(?: [A-Z][\w&-]+)*)\s+"
                    r"(?:also\s+)?(?:has|have|enjoys?|benefits?|retains?|commands?|possesses?|creates?|maintains?|are)\b", body)
    if pair and not any(word.lower() in own for word in pair.group(0).split()[:-1]):
        return True
    return False


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in re.split(r";\s+|,?\s+but\s+|;\s*however,?\s+", text) if part and part.strip()]


MISSING_NOTE = re.compile(r"\b(?:unavailable|not disclosed|undisclosed|not available|no confirmed|no public)\b", re.I)


def _business_only(text: str) -> bool:
    return not TIMING.search(re.sub(r"(?i)barriers? to entry", "", text)) and not VALUATION.search(text)


def _moat_score(clause: str) -> int:
    """Higher when the excerpt explains why the advantage exists."""
    score = 0
    if MOAT_CAUSE.search(clause):
        score += 3
    if _mechanism(clause):
        score += 3
    if MOAT_EFFECT.search(clause):
        score += 2
    elif MOAT_OUTCOME.search(clause):
        score += 1
    if re.search(MOAT.pattern + r"[^()]{0,25}\([^)]{6,}\)", clause, re.I):
        score += 2
    if re.match(r"[^:]{8,80}:\s+\S.{30,}", clause):
        score += 2
    if MOAT_GENERIC.search(clause):
        score -= 2
    return score


def _drop_label(clause: str, own: set[str]) -> str:
    """Drop a 'Label:' heading when a full sentence about the company follows."""
    match = re.match(r"[^:]{8,80}:\s+([A-Z][\w&-]+)(?:'s|’s)?\s.{40,}", clause)
    if match and match.group(1).lower() in own:
        return clause[clause.index(":") + 1:].strip()
    return clause


def moat_excerpt(sources: list[str], own: set[str]) -> str | None:
    """Pick the excerpt that best explains the company's advantage."""
    best, best_score = None, None
    for source in sources:
        for sentence in sentences(source):
            if not (MOAT.search(sentence) or _mechanism(sentence)):
                continue
            for clause in _clauses(sentence):
                named = bool(MOAT.search(clause))
                if not named:
                    if not (_mechanism(clause) and MOAT_EFFECT.search(clause)):
                        continue
                    # Without an explicit moat word, any other named owner disqualifies the clause.
                    if any(o.lower() not in own for o in re.findall(r"\b([A-Z][\w&-]+)(?:'s|’s)\b", clause)) or \
                            re.search(r"\b(?:incumbents?|peers?|industry-wide|hyperscalers' own|in-house)\b", clause, re.I):
                        continue
                if not _business_only(clause) or MISSING_NOTE.search(clause):
                    continue
                if MOAT_REJECT.search(MOAT_PROTECTIVE.sub(" ", clause)) or _foreign_owner(clause, own):
                    continue
                if re.match(r"(?i)\(\d\)|(?:and|or|which|while|as|so|then)\b", clause) or len(clause) > TEXT_LIMIT:
                    continue
                score = _moat_score(clause)
                if best_score is None or score > best_score:
                    best, best_score = clause, score
    return _finish(_drop_label(best, own)) if best else None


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
        what = plain_description(summary, name) if kind == "company" else short_description(summary)
        what_source = "provider"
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
        "fundamentals": fundamentals,
        "research_status": "ready" if allowed else ("stale" if status == "stale" else "unavailable"),
        "research_generated_at": research.get("generated_at") if allowed else None,
    }
