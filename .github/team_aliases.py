import re
import unicodedata

TEAM_ALIASES = {
    # Basketball aliases
    "lyon villeurbanne": "ldlc asvel",
    "asvel": "ldlc asvel",
    "zalgiris": "zalgiris kaunas",
    "bc zalgiris": "zalgiris kaunas",
    "maccabi": "maccabi tel aviv",
    "real madrid baloncesto": "real madrid",
    "fenerbahce beko": "fenerbahce",
    "la lakers": "los angeles lakers",
    "la clippers": "los angeles clippers",
    "okc thunder": "oklahoma city thunder",
    # Football aliases
    "tottenham": "tottenham hotspur",
    "spurs": "tottenham hotspur",
    "qpr": "queens park rangers",
    "wolves": "wolverhampton wanderers",
    "inter": "inter milan",
    "internazionale": "inter milan",
    "ac milan": "milan",
    "atletico madrid": "atletico de madrid",
    "athletic bilbao": "athletic club",
    "psg": "paris saint germain",
}

STRIP_TOKENS = {
    "fc", "cf", "sc", "ac", "as", "fk", "sk", "nk", "bk", "kk", "bc",
    "utd", "united", "city", "town", "club", "afc", "rsc", "sv", "bv", "cd", "ud",
}


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def normalize_key(name: str) -> str:
    ascii_text = strip_accents(name).lower()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", ascii_text)
    tokens = [t for t in cleaned.split() if t not in STRIP_TOKENS]
    base_key = " ".join(tokens) if tokens else " ".join(cleaned.split())
    return TEAM_ALIASES.get(base_key, base_key)
