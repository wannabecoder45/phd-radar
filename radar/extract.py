"""Rule-based extraction from advert text: deadlines, start dates, money, funding class,
requirements, country and topic relevance. No paid services and no language model."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .util import clean_text, host_of

# --------------------------------------------------------------------------- dates
MONTHS = {
    # English
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
    "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    # Dutch / German / Scandinavian / French / Spanish / Italian / Portuguese
    "januari": 1, "januar": 1, "jänner": 1, "janvier": 1, "enero": 1, "gennaio": 1, "janeiro": 1,
    "februari": 2, "februar": 2, "février": 2, "fevrier": 2, "febrero": 2, "febbraio": 2, "fevereiro": 2,
    "maart": 3, "märz": 3, "marz": 3, "mars": 3, "marts": 3, "marzo": 3, "março": 3,
    "avril": 4, "abril": 4, "aprile": 4,
    "mei": 5, "mai": 5, "maj": 5, "mayo": 5, "maggio": 5, "maio": 5,
    "juni": 6, "juin": 6, "junio": 6, "giugno": 6, "junho": 6,
    "juli": 7, "juillet": 7, "julio": 7, "luglio": 7, "julho": 7,
    "augustus": 8, "augusti": 8, "août": 8, "aout": 8, "agosto": 8,
    "septembre": 9, "septiembre": 9, "settembre": 9, "setembro": 9,
    "oktober": 10, "octobre": 10, "octubre": 10, "ottobre": 10, "outubro": 10,
    "novembre": 11, "noviembre": 11, "novembro": 11,
    "dezember": 12, "décembre": 12, "decembre": 12, "diciembre": 12, "dicembre": 12, "dezembro": 12,
}
_MONTH_RE = "|".join(sorted((re.escape(m) for m in MONTHS), key=len, reverse=True))
_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I)
_MDY = re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_ISO = re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b")
_NUM = re.compile(r"\b(\d{1,2})[./](\d{1,2})[./](20\d{2}|\d{2})\b")
_TIME = re.compile(r"\b(\d{1,2})[:.](\d{2})\s*(a\.?m\.?|p\.?m\.?)?|\b(\d{1,2})\s*(a\.?m\.?|p\.?m\.?)\b|\b(noon|midday|midnight)\b", re.I)

TZ_WORDS = [
    (r"\bAoE\b|anywhere on earth", "Etc/GMT+12"),
    (r"\b(?:GMT|BST|UK time|British time|London time)\b", "Europe/London"),
    (r"\bUTC\b", "UTC"),
    (r"\b(?:Irish time|Dublin time)\b", "Europe/Dublin"),
    (r"\b(?:CET|CEST|Central European(?: Summer)? Time)\b", "Europe/Brussels"),
    (r"\b(?:Dutch time|Amsterdam time|Netherlands time)\b", "Europe/Amsterdam"),
    (r"\b(?:Norwegian time|Oslo time)\b", "Europe/Oslo"),
    (r"\b(?:Swedish time|Stockholm time)\b", "Europe/Stockholm"),
    (r"\b(?:Danish time|Copenhagen time)\b", "Europe/Copenhagen"),
    (r"\b(?:Finnish time|EET|EEST|Helsinki time)\b", "Europe/Helsinki"),
    (r"\b(?:Italy time|Italian time|Rome time)\b", "Europe/Rome"),
    (r"\b(?:Swiss time|Zurich time)\b", "Europe/Zurich"),
    (r"\b(?:Vienna time|Austrian time)\b", "Europe/Vienna"),
]

COUNTRY_TZ = {
    "GB": "Europe/London", "IE": "Europe/Dublin", "NL": "Europe/Amsterdam", "BE": "Europe/Brussels",
    "DE": "Europe/Berlin", "FR": "Europe/Paris", "LU": "Europe/Luxembourg", "CH": "Europe/Zurich",
    "AT": "Europe/Vienna", "DK": "Europe/Copenhagen", "NO": "Europe/Oslo", "SE": "Europe/Stockholm",
    "FI": "Europe/Helsinki", "EE": "Europe/Tallinn", "CZ": "Europe/Prague", "ES": "Europe/Madrid",
    "PT": "Europe/Lisbon", "IT": "Europe/Rome", "PL": "Europe/Warsaw", "IS": "Atlantic/Reykjavik",
    "GR": "Europe/Athens", "US": "America/New_York", "CA": "America/Toronto", "AU": "Australia/Sydney",
    "NZ": "Pacific/Auckland", "SG": "Asia/Singapore", "EU": "Europe/Brussels",
}

DEADLINE_CUES = re.compile(
    r"(closing date|closes?(?: on)?|deadline(?: for applications)?|application deadline|apply (?:by|before|no later than)|"
    r"applications? (?:must be (?:received|submitted)|close|should be submitted)(?: by| on| before)?|last date|"
    r"submission deadline|sluitingsdatum|solliciteren (?:kan )?tot|reageren (?:kan )?tot|bewerbungsfrist|bewerbungsschluss|"
    r"bewerbung bis|sista ansökningsdag|sista dag för ansökan|søknadsfrist|ansøgningsfrist|hakuaika päättyy|"
    r"date limite|fecha l[ií]mite|plazo|scadenza)",
    re.I,
)
FUNDING_CUES = re.compile(r"(funding deadline|scholarship deadline|studentship deadline|for funding consideration|"
                          r"to be considered for (?:funding|a studentship|the scholarship)|funding application deadline)", re.I)
INTERNAL_CUES = re.compile(r"(internal deadline|nomination deadline|departmental deadline|internal selection|"
                           r"expression of interest deadline|eoi deadline)", re.I)
START_CUES = re.compile(r"(start(?:ing)? date|expected start|commenc\w+|start(?:ing|s)? (?:on|in|from)|"
                        r"position starts|to (?:begin|start) (?:on|in)|beginn|startdatum|tiltredelse|tillträde|aloitus|"
                        r"date de début|fecha de inicio)", re.I)
ASAP = re.compile(r"(as soon as possible|\basap\b|immediately|nach vereinbarung|zum nächstmöglichen|in overleg|snarast|"
                  r"etter avtale|enligt överenskommelse|by agreement|or as agreed|to be agreed|negotiable)", re.I)


def _year(y: str) -> int:
    value = int(y)
    return value + 2000 if value < 100 else value


def find_dates(text: str) -> list[tuple[date, int, int]]:
    """All dates in text with their character spans, in order of appearance."""
    found: list[tuple[date, int, int]] = []

    def add(y: int, m: int, d: int, start: int, end: int) -> None:
        try:
            found.append((date(y, m, d), start, end))
        except ValueError:
            pass

    for m in _DMY.finditer(text):
        add(int(m.group(3)), MONTHS[m.group(2).lower().rstrip(".")], int(m.group(1)), m.start(), m.end())
    for m in _MDY.finditer(text):
        add(int(m.group(3)), MONTHS[m.group(1).lower().rstrip(".")], int(m.group(2)), m.start(), m.end())
    for m in _ISO.finditer(text):
        add(int(m.group(1)), int(m.group(2)), int(m.group(3)), m.start(), m.end())
    for m in _NUM.finditer(text):
        add(_year(m.group(3)), int(m.group(2)), int(m.group(1)), m.start(), m.end())  # European day-first
    found.sort(key=lambda t: t[1])
    deduped: list[tuple[date, int, int]] = []
    for item in found:
        if deduped and item[1] < deduped[-1][2]:
            continue
        deduped.append(item)
    return deduped


def _time_near(text: str) -> tuple[time | None, bool]:
    m = _TIME.search(text)
    if not m:
        return None, False
    if m.group(6):
        word = m.group(6).lower()
        return (time(23, 59) if word == "midnight" else time(12, 0)), True
    if m.group(1):
        h, mi, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    else:
        h, mi, ampm = int(m.group(4)), 0, (m.group(5) or "").lower()
    if ampm.startswith("p") and h < 12:
        h += 12
    if ampm.startswith("a") and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None, False
    return time(h, mi), True


def _tz_near(text: str, default_tz: str) -> str:
    for pattern, tz in TZ_WORDS:
        if re.search(pattern, text, re.I):
            return tz
    return default_tz


def sentence_around(text: str, start: int, end: int, width: int = 160) -> str:
    left = max(0, start - width // 2)
    if left > 0:
        space = text.rfind(" ", 0, left)
        left = space + 1 if space != -1 and left - space < 30 else left
    right = min(len(text), end + width)
    if right < len(text):
        space = text.find(" ", right)
        right = space if space != -1 and space - right < 30 else right
    return clean_text(text[left:right], 260)


def to_utc(local_iso: str, tz: str) -> str:
    """Convert 'YYYY-MM-DDTHH:MM' in an IANA zone to a UTC ISO string."""
    dt = datetime.fromisoformat(local_iso)
    aware = dt.replace(tzinfo=ZoneInfo(tz))
    return aware.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


def _deadline_after(text: str, cue_end: int, default_tz: str, window: int = 140) -> dict | None:
    chunk = text[cue_end: cue_end + window]
    dates = find_dates(chunk)
    if not dates:
        return None
    d, s, e = dates[0]
    tail = chunk[max(0, s - 40): e + 60]
    t, stated = _time_near(tail)
    tz = _tz_near(tail, default_tz)
    local = datetime.combine(d, t or time(23, 59)).strftime("%Y-%m-%dT%H:%M")
    return {"local": local, "tz": tz, "time_stated": stated, "utc": to_utc(local, tz),
            "evidence": sentence_around(text, max(0, cue_end - 60), cue_end + e)}


def extract_deadlines(text: str, default_tz: str = "Europe/London") -> dict:
    """Find academic, funding and internal deadlines after their cue phrases."""
    out: dict = {}
    for key, cue in (("internal_deadline", INTERNAL_CUES), ("funding_deadline", FUNDING_CUES)):
        m = cue.search(text)
        if m:
            found = _deadline_after(text, m.end(), default_tz)
            if found:
                out[key] = found
    for m in DEADLINE_CUES.finditer(text):
        preceding = text[max(0, m.start() - 30): m.start()].lower()
        if any(word in preceding for word in ("funding", "internal", "nomination", "scholarship")):
            continue
        found = _deadline_after(text, m.end(), default_tz)
        if found and found.get("utc") != (out.get("funding_deadline") or {}).get("utc"):
            out["academic_deadline"] = found
            break
    return out


def extract_start(text: str) -> dict:
    out = {"date": None, "asap": False, "flexible": False, "evidence": None}
    m = START_CUES.search(text)
    if m:
        chunk = text[m.end(): m.end() + 120]
        dates = find_dates(chunk)
        month_only = re.search(rf"\b({_MONTH_RE})\.?\s+(20\d{{2}})\b", chunk, re.I)
        if dates:
            out["date"] = dates[0][0].isoformat()
        elif month_only:
            month = MONTHS[month_only.group(1).lower()]
            out["date"] = date(int(month_only.group(2)), month, 1).isoformat()
        out["evidence"] = sentence_around(text, m.start(), m.end() + 80)
        if ASAP.search(chunk):
            out["asap"] = not out["date"] or bool(re.search(r"as soon as possible|asap|immediately", chunk, re.I))
            out["flexible"] = bool(re.search(r"agreement|agreed|overleg|avtale|överenskommelse|negotiable|vereinbarung", chunk, re.I))
    elif ASAP.search(text):
        hit = ASAP.search(text)
        out["asap"] = bool(re.search(r"as soon as possible|asap|immediately|nächstmöglichen|snarast", hit.group(0), re.I))
        out["flexible"] = not out["asap"]
        out["evidence"] = sentence_around(text, hit.start(), hit.end())
    return out


# --------------------------------------------------------------------------- money and funding
CURRENCY_SYMBOLS = {"£": "GBP", "€": "EUR", "$": "USD", "chf": "CHF", "gbp": "GBP", "eur": "EUR", "euro": "EUR",
                    "euros": "EUR", "usd": "USD", "sek": "SEK", "nok": "NOK", "dkk": "DKK", "cad": "CAD", "aud": "AUD",
                    "nzd": "NZD", "sgd": "SGD", "czk": "CZK"}
_AMOUNT = r"(\d{1,3}(?:[ ,.\u00a0'’]\d{3})+(?:[.,]\d{1,2})?|\d{3,6}(?:[.,]\d{1,2})?)"
_MONEY = re.compile(
    rf"(?:(£|€|\$|\b(?:GBP|EUR|USD|CHF|SEK|NOK|DKK|CAD|AUD|NZD|SGD|CZK)\b)\s?{_AMOUNT})|(?:{_AMOUNT}\s?(?:(£|€)|\b(GBP|EUR|USD|CHF|SEK|NOK|DKK|CAD|AUD|NZD|SGD|CZK|euros?|kr)\b))",
    re.I,
)
_PER_MONTH = re.compile(r"(per month|a month|/\s?month|monthly|p\.?m\.?\b|per maand|pro monat|monatlich|i måneden|per månad|kuukaudessa|par mois|al mes)", re.I)
_PER_YEAR = re.compile(r"(per annum|per year|a year|/\s?year|annual|annually|p\.?a\.?\b|per jaar|pro jahr|jährlich|per år|om året|vuodessa|par an|al año)", re.I)


def _parse_amount(raw: str) -> float | None:
    s = raw.replace("\u00a0", " ").replace("’", "'").strip()
    if re.fullmatch(r"\d{1,3}(?:[ ,.']\d{3})+", s):
        return float(re.sub(r"[ ,.']", "", s))
    m = re.fullmatch(r"(\d{1,3}(?:[ ,.']\d{3})+)([.,])(\d{1,2})", s)
    if m:
        return float(re.sub(r"[ ,.']", "", m.group(1)) + "." + m.group(3))
    m = re.fullmatch(r"(\d{3,6})(?:[.,](\d{1,2}))?", s)
    if m:
        return float(m.group(1) + ("." + m.group(2) if m.group(2) else ""))
    return None


def extract_money(text: str, country: str | None = None) -> list[dict]:
    out: list[dict] = []
    for m in _MONEY.finditer(text):
        symbol = m.group(1) or m.group(4) or m.group(5)
        raw = m.group(2) or m.group(3)
        amount = _parse_amount(raw or "")
        if amount is None or amount < 300:
            continue
        sym = (symbol or "").lower()
        if sym == "kr":
            currency = {"SE": "SEK", "NO": "NOK", "DK": "DKK"}.get(country or "", "SEK")
        else:
            currency = CURRENCY_SYMBOLS.get(sym, "EUR")
        context = text[max(0, m.start() - 80): m.end() + 80]
        period = "month" if _PER_MONTH.search(context) else ("year" if _PER_YEAR.search(context) else None)
        if period is None:
            period = "month" if amount < 9000 else "year"
        basis = "gross" if re.search(r"gross|brutto|bruto", context, re.I) else (
            "tax-free" if re.search(r"tax[- ]free|tax exempt|non-taxable", context, re.I) else None)
        before = text[max(0, m.start() - 30): m.start()]
        if re.search(r"\bfees?\b|tuition|bench fee", before, re.I):
            kind = "fee"
        elif re.search(r"\bfees?\b|tuition", text[max(0, m.start() - 60): m.start()], re.I) and not re.search(r"stipend|salary", before, re.I):
            kind = "fee"
        else:
            kind = "pay"
        out.append({"amount": amount, "currency": currency, "period": period, "basis": basis, "kind": kind,
                    "context": clean_text(context, 200)})
    return out


SALARIED = re.compile(
    r"(\bsalary\b|gross (?:monthly |annual )?(?:salary|pay)|employment contract|temporary employment|fixed[- ]term (?:contract|position|employment)|"
    r"\b(?:tv-?l|tvöd)\b|\be ?13\b|salary scale|\bcao\b|promovend|doctoral student employment|anställning som doktorand|"
    r"doktorgradsstipendiat|\bsko ?1017\b|pension (?:contribution|scheme)|university assistant|praedoc|prae doc|"
    r"wissenschaftliche[rs]? mitarbeiter|doctoral researcher post|employed (?:as|by|on)|you will be employed)",
    re.I,
)
SELF_FUNDED = re.compile(r"(self[- ]funded|no funding (?:is )?(?:available|attached)|applicants? (?:must|will need to|should) "
                         r"(?:secure|find|provide) (?:their own )?funding|funding is not (?:available|provided)|unfunded)", re.I)
HOME_ONLY = re.compile(r"((?:uk|home)[- ](?:fee )?(?:students|applicants|candidates) only|only (?:available|open) to (?:uk|home)|"
                       r"home fee status (?:is )?(?:required|only)|must (?:be|qualify as) (?:a )?(?:uk|home) student|uk residents only|"
                       r"(?:eu|eea)(?:/eea)? (?:nationals|citizens|students) only|not open to international)", re.I)
PLAUSIBLE_ANNUAL_PAY = {"GBP": 8000, "EUR": 8400, "USD": 9000, "CHF": 9000, "DKK": 60000, "SEK": 90000, "NOK": 90000,
                        "CZK": 200000, "PLN": 36000, "AUD": 13000, "CAD": 12000, "NZD": 14000, "SGD": 11000}
INTL_OK = re.compile(r"(open to (?:all|international|uk and international|home and international)(?: students| applicants| nationalities)?|"
                     r"international (?:students|applicants|candidates) (?:are|will be) (?:eligible|welcome|considered)|"
                     r"(?:all|any) nationalit(?:y|ies)|regardless of nationality|funding for: .*international)", re.I)
INTL_FEES = re.compile(r"(full (?:international|overseas) (?:tuition )?fees?|(?:international|overseas) fees? (?:are |will be )?(?:covered|paid|waived)|"
                       r"(?:tuition )?fees? at the (?:international|overseas) rate|"
                       r"(?:fee|fees) difference (?:will be |is )?(?:covered|waived|funded|met)|covers? (?:the )?(?:full )?(?:international|overseas) fee|"
                       r"full fees? (?:at|for) (?:all|any|international))", re.I)
FEES_LIMITED = re.compile(r"(limited number of international|international (?:fee|fees).{0,60}(?:not guaranteed|cannot guarantee|may not)|"
                          r"fees? at the (?:uk|home) rate only|(?:home|uk) fees? only)", re.I)
STIPEND = re.compile(r"(stipend|studentship|scholarship|bursary|maintenance (?:grant|allowance)|living allowance|fully funded|full funding|tax[- ]free)", re.I)
COMPETITIVE = re.compile(r"(competition|competitive|nominat\w+|ranked|ranking|awarded on (?:academic )?merit|open call|call for applications|"
                         r"panel|selection committee)", re.I)
GUARANTEED = re.compile(r"(all (?:admitted|accepted) (?:students|candidates) (?:receive|are offered|are guaranteed)|guaranteed funding|"
                        r"funding (?:is )?guaranteed|fully funded for all)", re.I)
MSCA = re.compile(r"(marie (?:sk[łl]odowska[- ])?curie|\bmsca\b|doctoral network|horizon[- ]msca)", re.I)
PARTIAL = re.compile(r"(partial(?:ly)? funded|partial funding|fees? only|tuition (?:fee )?waiver only|contribution towards|top[- ]up)", re.I)


def classify_funding(text: str, country: str | None = None) -> dict:
    """Classify the funding package and pull out the facts used by the eligibility engine."""
    # jobs.ac.uk prints "Salary:" in front of studentship stipends; that label is not employment.
    t = re.sub(r"\bsalary\s*:\s*(?=[^.]{0,90}(?:stipend|studentship|fully funded|funded|fees|not specified|ukri|tax|bursary))",
               "", text, flags=re.I)
    money = [m for m in extract_money(t, country) if m["kind"] == "pay"]
    home_only = bool(HOME_ONLY.search(t))
    intl_ok = bool(INTL_OK.search(t)) and not home_only
    fees_intl = bool(INTL_FEES.search(t))
    fees_limited = bool(FEES_LIMITED.search(t))
    salaried = bool(SALARIED.search(t))
    if salaried and country in ("GB", "IE", "US", "CA", "AU", "NZ") and re.search(r"studentship|stipend|scholarship", t, re.I) \
            and not re.search(r"employment contract|employed (?:as|by|on)|fixed[- ]term (?:contract|employment)|you will be employed", t, re.I):
        salaried = False
    stipend = bool(STIPEND.search(t))
    msca = bool(MSCA.search(t))
    employment_country = country in {"NL", "DE", "DK", "NO", "SE", "FI", "CH", "AT", "LU", "EE"}

    if SELF_FUNDED.search(t) and not (stipend or salaried):
        cls = "self_funded"
    elif salaried or (msca and (employment_country or "employ" in t.lower())):
        cls = "salaried"
    elif home_only:
        cls = "partial"
    elif PARTIAL.search(t) and not re.search(r"fully funded|full funding", t, re.I):
        cls = "partial"
    elif GUARANTEED.search(t):
        cls = "guaranteed_package"
    elif stipend and (intl_ok or fees_intl) and not fees_limited:
        cls = "competitive_full_scholarship" if COMPETITIVE.search(t) else "fully_funded_international"
    elif stipend and fees_limited:
        cls = "competitive_full_scholarship"
    elif stipend:
        cls = "unconfirmed"
    else:
        cls = "unconfirmed"

    # Use the starting figure of a salary range ("EUR 2,901 rising to EUR 3,707") and ignore small allowances
    # (mobility or family allowances, research budgets) below a plausible living amount.
    candidates = [{**m, "annual": m["amount"] * 12 if m["period"] == "month" else m["amount"]} for m in money]
    plausible = [c for c in candidates if c["annual"] >= PLAUSIBLE_ANNUAL_PAY.get(c["currency"], 8400)]
    best = min(plausible, key=lambda c: c["annual"]) if plausible else (max(candidates, key=lambda c: c["annual"]) if candidates else None)
    ranged = len({round(c["annual"]) for c in plausible}) > 1
    intl_fees: bool | str | None
    if fees_limited:
        intl_fees = "limited"
    elif fees_intl:
        intl_fees = True
    elif home_only:
        intl_fees = False
    elif cls == "salaried":
        intl_fees = True
    else:
        intl_fees = None
    return {
        "class": cls,
        "currency": best["currency"] if best else None,
        "annual_amount": round(best["annual"]) if best else None,
        "amount_basis": ((best["basis"] + ", " if best["basis"] else "") + ("starting figure of a range, " if ranged else "") + "from advert") if best else None,
        "international_eligible": False if home_only else (True if (intl_ok or cls == "salaried" or msca) else None),
        "international_fees_covered": intl_fees,
        "mobility_rule": "msca" if msca else None,
        "competitive": bool(COMPETITIVE.search(t)),
        "evidence": [{"field": "money", "note": best["context"]}] if best else [],
    }


# --------------------------------------------------------------------------- requirements
UG_FIRST = re.compile(r"\b(first[- ]class|1st class|first class honours)\b", re.I)
UG_21 = re.compile(r"\b(2[:.]1|upper second(?:[- ]class)?|2\.i\b)", re.I)
UG_22 = re.compile(r"\b(2[:.]2|lower second(?:[- ]class)?)\b", re.I)
MUST = re.compile(r"(must|required|requirement|minimum|at least|essential|need to hold|should hold|are expected to have)", re.I)
SOFT = re.compile(r"(normally|usually|typically|ideally|preferably|desirable|or equivalent experience|or relevant (?:professional |work )?experience|exceptionally)", re.I)
MASTERS = re.compile(r"(master'?s(?: degree)?|\bm\.?sc\b|\bm\.?a\.?\b|\bmres\b|\bmphil\b|research master|second[- ]cycle|five[- ]year (?:degree|graduation))", re.I)
MASTERS_NOT_REQ = re.compile(r"(master'?s (?:degree )?is not (?:required|a prerequisite|essential)|without a master|no master'?s (?:is )?required)", re.I)
SUPERSEDE = re.compile(r"((?:or|alternatively|otherwise) (?:a )?master'?s (?:degree )?(?:with|at) (?:merit|distinction|a good)|"
                       r"master'?s .{0,60}(?:in lieu|instead) of|applicants? without a 2[:.]1.{0,80}master|"
                       r"(?:2[:.]1|upper second).{0,40}or (?:a )?(?:relevant )?master)", re.I)
DISTINCTION = re.compile(r"(master'?s (?:degree )?(?:with|at) distinction|distinction (?:in|at) (?:the |your |a )?master)", re.I)
MERIT = re.compile(r"(master'?s (?:degree )?(?:with|at) (?:a )?(?:high )?merit|(?:high )?merit (?:in|at) (?:the |your |a )?master|(\d{2}) ?(?:%|per ?cent) (?:or above )?(?:in|at|overall) (?:a |the |your )?(?:taught )?master)", re.I)
DISS_DIST = re.compile(r"(distinction (?:in|for) (?:the |your )?dissertation|dissertation (?:mark )?(?:of )?(?:at least )?70)", re.I)
METHODS = re.compile(r"(research (?:methods|training) (?:requirement|training|master)|esrc[- ](?:recognised|accredited)|methods training|prior research training)", re.I)
ECTS = re.compile(r"(\d{2,3})\s*(?:ects|credits|hp|study points|studiepoeng)", re.I)
THESIS = re.compile(r"thesis (?:of|worth|with) (?:at least |a minimum of )?(\d{2})\s*(?:ects|credits)", re.I)
IELTS = re.compile(r"ielts[^0-9]{0,30}(\d(?:\.\d)?)", re.I)
TOEFL = re.compile(r"toefl[^0-9]{0,30}(\d{2,3})", re.I)
LANG = re.compile(r"(fluen\w+|good|excellent|proficien\w+|command of|knowledge of|working knowledge of)\s+(?:spoken and written\s+|written and spoken\s+|oral and written\s+)?"
                  r"(dutch|german|swedish|norwegian|danish|finnish|french|spanish|italian|portuguese|welsh|czech|estonian|icelandic)", re.I)
LANG_REQ = re.compile(r"(dutch|german|swedish|norwegian|danish|finnish|french|spanish|italian|portuguese|welsh|czech) (?:language )?(?:skills )?(?:is|are) (?:required|essential|a requirement|mandatory)", re.I)
LANG_SOFT = re.compile(r"(desirable|an advantage|advantageous|an asset|a plus|willing(?:ness)? to learn|beneficial|preferred)", re.I)
EXPERIENCE = re.compile(r"((?:professional|industry|work|journalistic|newsroom|practitioner|practical) (?:experience|background).{0,80}"
                        r"(?:considered|valued|welcome|advantage|asset|substitute|in lieu|taken into account))", re.I)
CURRENT = re.compile(r"(final[- ]year|currently (?:completing|enrolled|studying)|expect(?:ed|ing) to (?:complete|graduate)|about to complete|"
                     r"(?:will|must) (?:have )?complet\w+ .{0,40}before (?:the )?start|by the (?:start|time of appointment))", re.I)
AT_APPLICATION = re.compile(r"((?:must|should) (?:have )?(?:completed|hold|obtained|been awarded) .{0,60}(?:by|before|at) (?:the )?(?:application )?deadline|"
                            r"final (?:grade|evaluation|transcript)s? (?:must be |is )?(?:available|obtained) (?:by|before) the (?:application )?deadline)", re.I)
SUBJECTS = {
    "communication": r"communication", "media": r"\bmedia\b", "journalism": r"journalis", "political science": r"political science|politics",
    "sociology": r"sociolog", "social science": r"social scienc", "computer science": r"computer science|informatics",
    "data science": r"data science", "information science": r"information science|information studies",
    "statistics": r"statistic", "mathematics": r"mathematic", "law": r"\blaw\b|legal studies", "economics": r"economic",
    "psychology": r"psycholog", "humanities": r"humanities", "engineering": r"engineering", "philosophy": r"philosoph",
}
TECHNICAL = {"computer science", "mathematics", "statistics", "engineering", "data science"}


def _near(text: str, m: re.Match, pattern: re.Pattern, width: int = 120) -> bool:
    return bool(pattern.search(text[max(0, m.start() - width): m.end() + width]))


def extract_requirements(text: str) -> dict:
    t = text
    req: dict = {"evidence": []}

    def note(field: str, m: re.Match) -> None:
        req["evidence"].append({"field": field, "note": sentence_around(t, m.start(), m.end())})

    for level, pattern in (("first", UG_FIRST), ("2:1", UG_21), ("2:2", UG_22)):
        m = pattern.search(t)
        if m:
            compulsory = True if _near(t, m, MUST) and not _near(t, m, SOFT) else (False if _near(t, m, SOFT) else None)
            req["min_ug"] = {"level": level, "compulsory": compulsory, "text": sentence_around(t, m.start(), m.end())}
            note("min_ug", m)
            break
    if MASTERS_NOT_REQ.search(t):
        req["masters_required"] = False
    else:
        m = MASTERS.search(t)
        if m and _near(t, m, MUST, 90):
            req["masters_required"] = True
            note("masters_required", m)
    m = SUPERSEDE.search(t)
    if m:
        req["masters_can_supersede_ug"] = True
        note("masters_can_supersede_ug", m)
        if req.get("masters_required") is True:
            req["masters_required"] = None  # the master's is an alternative route, not an extra requirement
    m = DISTINCTION.search(t)
    if m:
        req["masters_grade"] = {"level": "distinction", "compulsory": not _near(t, m, SOFT), "text": sentence_around(t, m.start(), m.end())}
        note("masters_grade", m)
    else:
        m = MERIT.search(t)
        if m:
            pct = int(m.group(2)) if m.group(2) else None
            req["masters_grade"] = {"level": "high_merit" if (pct and pct >= 65) or "high" in m.group(0).lower() else "merit",
                                    "percent": pct, "compulsory": not _near(t, m, SOFT), "text": sentence_around(t, m.start(), m.end())}
            note("masters_grade", m)
    m = DISS_DIST.search(t)
    if m:
        req["dissertation_distinction_required"] = True
        note("dissertation_distinction_required", m)
    m = METHODS.search(t)
    if m:
        req["research_methods_required"] = True
        req["research_methods_text"] = sentence_around(t, m.start(), m.end())
    for m in ECTS.finditer(t):
        value = int(m.group(1))
        if 60 <= value <= 360 and _near(t, m, MUST, 80):
            req["ects_min"] = max(value, req.get("ects_min") or 0)
            req["ects_text"] = sentence_around(t, m.start(), m.end())
    m = THESIS.search(t)
    if m:
        req["thesis_min_ects"] = int(m.group(1))
    english: dict = {}
    if (m := IELTS.search(t)):
        english["ielts"] = float(m.group(1))
    if (m := TOEFL.search(t)):
        english["toefl"] = int(m.group(1))
    if english or re.search(r"(fluent|excellent|good|proficient) (?:command of )?(?:spoken and written |written and spoken |oral and written )?english", t, re.I):
        english["text"] = "English language requirement stated"
        english["test_required"] = bool(english.get("ielts") or english.get("toefl")) or None
        req["english"] = english
    langs = []
    for m in LANG.finditer(t):
        lang = m.group(2).capitalize()
        level = "desirable" if _near(t, m, LANG_SOFT, 70) else "required"
        langs.append({"language": lang, "level": level, "text": sentence_around(t, m.start(), m.end())})
    for m in LANG_REQ.finditer(t):
        langs.append({"language": m.group(1).capitalize(), "level": "required", "text": sentence_around(t, m.start(), m.end())})
    if langs:
        merged: dict[str, dict] = {}
        for item in langs:
            prev = merged.get(item["language"])
            if prev is None or (prev["level"] == "desirable" and item["level"] == "required"):
                merged[item["language"]] = item
        req["other_languages"] = list(merged.values())
    if (m := EXPERIENCE.search(t)):
        req["professional_experience_considered"] = True
        note("professional_experience_considered", m)
    if CURRENT.search(t):
        req["current_masters_students_can_apply"] = True
    if (m := AT_APPLICATION.search(t)):
        req["degree_required_by"] = "application"
        note("degree_required_by", m)
    window = " ".join(re.findall(r"(?:degree|master'?s|background|bachelor'?s|qualification)s? in ([^.;:]{3,180})", t, re.I))
    subjects = [name for name, pat in SUBJECTS.items() if re.search(pat, window, re.I)]
    if subjects:
        req["subject_areas"] = subjects
        req["subject_technical_only"] = all(s in TECHNICAL for s in subjects)
    if not req["evidence"]:
        req.pop("evidence")
    return req


# --------------------------------------------------------------------------- classification helpers
PHD = re.compile(r"(\bph\.?\s?d\b|doctoral|doctorate|\bdphil\b|promovend|promotie|doktorand|doctorand|doktorgrad|stipendiat|"
                 r"väitöskirja|tohtori|pre-?doctoral|pre-?doc\b|prae-?doc|praedoc|doctoral researcher|doctoral candidate|studentship|"
                 r"dottorato|doctorado|doutoramento|doctorat\b|research degree scholarship)", re.I)
NOT_PHD = re.compile(r"(post-?doc|postdoctoral|post-doctoral|lecturer|professor|tenure|assistant professor|associate professor|"
                     r"coordinator|administrator|manager|officer|technician|engineer\b|clinician|nurse|head of|director)", re.I)


REQUIRES_PHD = re.compile(r"(?:with|holding|having|requires?|required)\s+(?:a\s+)?(?:completed\s+)?ph\.?\s?d\b|\bph\.?d\.?\s+(?:holder|required|graduate)", re.I)


# Job titles that ask for a PhD rather than offer one ("Generative AI Associate (PhD)"), and generic page links.
JOB_TITLE = re.compile(r"\b(?:associate|annotator|contractor|consultant|tutor|trainer|engineer|developer|analyst|manager|specialist|"
                       r"lecturer|professor|fellow(?!ship)|coordinator|officer|assistant professor|technician)\b|flexible hours", re.I)
PHD_ROLE = re.compile(r"(?:ph\.?d|doctoral|doctorate)[ -](?:candidate|student|position|studentship|researcher|fellowship|scholarship|project|vacanc)|"
                      r"studentships?|doktorand|promovend|stipendiat|doctorant|dottorato|ph\.?d (?:in|on|at)\b", re.I)
GENERIC_TITLE = re.compile(r"^(?:open positions?|offene stellen|vacanc(?:y|ies)|jobs?|careers?|work with us|join us|apply(?: now)?|how to apply|"
                           r"(?:our )?(?:funded )?(?:phd|doctoral|research) (?:degrees?|programmes?|programs?|study|studies|opportunities)|"
                           r"funded doctoral training programmes?|doctoral (?:school|education|training programmes?)|"
                           r"\d+ \w+ doctoral training partnerships|[ée]cole doctorale .*|(?!.*(?:ph\.?d|doctora|studentship|scholarship|fellowship))(?:hochschule|universit[äa]t|universit[ée]|university) (?:f[üu]r|of|de) .{3,70}|phd (?:degrees?|programmes?)|postgraduate research|research degrees?|study with us)\.?$", re.I)


def stale_title(title: str, now_year: int, month: int) -> bool:
    """True for a link to a past round, such as "PhD Scholarships Call for 2025" seen in 2026."""
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", title or "")]
    if not years or re.search(r"20\d\d\s*[/-]\s*(?:20)?\d\d", title or ""):
        return False
    latest = max(years)
    return latest < now_year or (latest == now_year and month >= 10 and re.search(r"\bcall\b|\bround\b", title or "", re.I) is not None)


def is_phd(title: str, text: str = "") -> bool:
    title = title or ""
    if REQUIRES_PHD.search(title) or GENERIC_TITLE.search(title.strip()):
        return False
    if JOB_TITLE.search(title) and not PHD_ROLE.search(title):
        return False
    if NOT_PHD.search(title) and not re.search(r"ph\.?d|doctoral|studentship", title, re.I):
        return False
    if re.search(r"post-?doc|postdoctoral", title, re.I):
        return False
    return bool(PHD.search(title) or PHD.search((text or "")[:1500]))


TLD_COUNTRY = {"uk": "GB", "nl": "NL", "de": "DE", "be": "BE", "se": "SE", "dk": "DK", "no": "NO", "fi": "FI", "ch": "CH",
               "at": "AT", "ie": "IE", "fr": "FR", "lu": "LU", "es": "ES", "pt": "PT", "it": "IT", "ee": "EE", "cz": "CZ",
               "pl": "PL", "is": "IS", "si": "SI", "hr": "HR", "gr": "GR", "hu": "HU", "sk": "SK", "lt": "LT", "lv": "LV",
               "mt": "MT", "cy": "CY", "ro": "RO", "bg": "BG", "ca": "CA", "au": "AU", "nz": "NZ", "sg": "SG"}
PLACE_COUNTRY = {
    "london": "GB", "cardiff": "GB", "manchester": "GB", "edinburgh": "GB", "glasgow": "GB", "oxford": "GB", "cambridge": "GB",
    "amsterdam": "NL", "utrecht": "NL", "rotterdam": "NL", "groningen": "NL", "leiden": "NL", "nijmegen": "NL", "tilburg": "NL",
    "berlin": "DE", "munich": "DE", "münchen": "DE", "hamburg": "DE", "mannheim": "DE", "cologne": "DE", "bremen": "DE",
    "brussels": "BE", "leuven": "BE", "ghent": "BE", "antwerp": "BE", "stockholm": "SE", "gothenburg": "SE", "lund": "SE",
    "uppsala": "SE", "copenhagen": "DK", "aarhus": "DK", "odense": "DK", "oslo": "NO", "bergen": "NO", "trondheim": "NO",
    "helsinki": "FI", "tampere": "FI", "turku": "FI", "zurich": "CH", "zürich": "CH", "geneva": "CH", "lausanne": "CH",
    "vienna": "AT", "wien": "AT", "salzburg": "AT", "dublin": "IE", "galway": "IE", "cork": "IE", "paris": "FR",
    "luxembourg": "LU", "barcelona": "ES", "madrid": "ES", "lisbon": "PT", "porto": "PT", "milan": "IT", "florence": "IT",
    "rome": "IT", "bologna": "IT", "tartu": "EE", "tallinn": "EE", "prague": "CZ",
}


INSTITUTION_HINTS = {
    "aalto": "FI", "ntnu": "NO", "eth zürich": "CH", "eth zurich": "CH", "epfl": "CH", "ku leuven": "BE", "ghent university": "BE",
    "vrije universiteit brussel": "BE", "vrije universiteit amsterdam": "NL", "tu delft": "NL", "delft university": "NL",
    "lmu": "DE", "max planck": "DE", "sciences po": "FR", "bocconi": "IT", "european university institute": "IT", "trinity college dublin": "IE",
    "universitat oberta de catalunya": "ES", "uoc": "ES", "kth": "SE", "chalmers": "SE", "university of warmia": "PL",
    "universidade católica portuguesa": "PT", "centralesupélec": "FR", "dcu": "IE", "dublin city university": "IE",
    "university college dublin": "IE", "university of copenhagen": "DK", "lund university": "SE", "university of oslo": "NO",
    "university of gothenburg": "SE", "university of helsinki": "FI", "university of groningen": "NL", "university of amsterdam": "NL",
}


def institution_country(institution: str = "") -> str | None:
    lowered = (institution or "").lower()
    for hint, code in INSTITUTION_HINTS.items():
        if re.search(rf"\b{re.escape(hint)}\b", lowered):
            return code
    return None


def detect_country(text: str = "", url: str = "", institution: str = "") -> str | None:
    host = host_of(url)
    lowered = f"{institution} {text[:400]}".lower()
    for hint, code in INSTITUTION_HINTS.items():
        if re.search(rf"\b{re.escape(hint)}\b", lowered):
            return code
    aggregator = any(a in host for a in ("jobs.ac.uk", "euraxess", "academicpositions", "ecrea", "nature.com", "timeshighereducation", "findaphd"))
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    if not aggregator and (host.endswith(".ac.uk") or tld == "uk"):
        return "GB"
    blob = f"{institution} {text[:600]}".lower()
    for place, code in PLACE_COUNTRY.items():
        if re.search(rf"\b{re.escape(place)}\b", blob):
            return code
    if aggregator:
        return "GB" if "jobs.ac.uk" in host and re.search(r"\b(?:uk|united kingdom|england|scotland|wales|london)\b|universit(?:y|ies) of [a-z]+", lowered) else None
    return TLD_COUNTRY.get(tld)


def _compile(terms: list[str]) -> list[re.Pattern]:
    return [re.compile(t, re.I) for t in terms]


BOILERPLATE = re.compile(
    r"(?:information |news )?for (?:the )?(?:press|journalists|media)\b|journalists and (?:the )?press|press (?:and|&) (?:media|journalists)|"
    r"press (?:office|room|releases?|contacts?)|media (?:relations|enquiries|contacts?|centre|center)|follow us(?: on [a-z ,&]{0,60})?|"
    r"(?:share|find us) on [a-z ,&]{0,60}|social media (?:links|channels|accounts|icons)|subscribe to (?:our )?(?:newsletter|updates)|"
    r"newsletter sign[- ]?up|sign up (?:for|to) (?:our )?newsletter|cookie (?:policy|settings|preferences)|privacy (?:policy|notice|statement)|"
    r"accessibility statement|modern slavery statement|freedom of information", re.I)


def relevance(title: str, text: str, topics: dict) -> dict:
    """Transparent keyword score on a 0-30 scale with the matched terms.

    Menu and footer phrases ("information for journalists", "follow us on social media") are removed first. Groups listed
    as weak in topics.yml count only when the title or a tier-1 group also matches, because their words are common in
    page furniture and in unrelated fields."""
    title = title or ""
    body = BOILERPLATE.sub(" ", text or "")
    hits: list[dict] = []
    score = 0.0
    weights = {"tier1": (8, 5), "tier2": (4, 2.5), "dissertation": (5, 3)}
    for tier, (w_title, w_body) in weights.items():
        for label, terms in (topics.get(tier) or {}).items():
            pats = _compile(terms)
            in_title = any(p.search(title) for p in pats)
            in_body = in_title or any(p.search(body) for p in pats)
            if in_title:
                score += w_title
                hits.append({"tier": tier, "label": label, "where": "title", "points": w_title})
            elif in_body:
                score += w_body
                hits.append({"tier": tier, "label": label, "where": "text", "points": w_body})
    weak = set(topics.get("weak_groups") or [])
    corroborated = any(h["where"] == "title" for h in hits) or any(h["tier"] == "tier1" for h in hits)
    if weak and not corroborated:
        dropped = [h for h in hits if h["label"] in weak]
        if dropped:
            hits = [h for h in hits if h["label"] not in weak]
            score -= sum(h["points"] for h in dropped)
    negative = [n for n in (topics.get("negative") or []) if re.search(n, f"{title} {body[:2000]}", re.I)]
    has_tier1 = any(h["tier"] == "tier1" for h in hits)
    if negative and not has_tier1:
        score -= 10
    return {"score": max(0.0, min(30.0, score)), "hits": hits, "negative": negative}
