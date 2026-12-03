"""What kind of source each news item is, decided by code from its publisher and wording.

This labels sources; it does not score them. A company's own press release is the
primary source for its announcements, so "Company announcement" is not a mark against
it. The labels let the reader see what a write-up rests on, and catch the weak case
where the only support is commentary written because the stock moved.
"""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlsplit

from pydantic import BaseModel


class SourceKind(StrEnum):
    FILING = "Filing"
    COMPANY = "Company announcement"
    NEWS = "News report"
    COMMENTARY = "Commentary"
    OTHER = "Other source"


# Matched against the publisher name and the link's host, lowercased. Names are
# specific on purpose: "MT Newswires" is a news service, not a press-release wire.
PUBLISHERS: dict[SourceKind, tuple[str, ...]] = {
    SourceKind.FILING: ("sec.gov", "sec filing", "edgar"),
    SourceKind.COMPANY: (
        "business wire",
        "businesswire",
        "pr newswire",
        "prnewswire",
        "globenewswire",
        "globe newswire",
        "accesswire",
        "newsfile",
        "einpresswire",
        "ein presswire",
        "newswire.ca",
    ),
    SourceKind.NEWS: (
        "reuters",
        "associated press",
        "apnews",
        "bloomberg",
        "wall street journal",
        "wsj",
        "dow jones",
        "financial times",
        "ft.com",
        "cnbc",
        "marketwatch",
        "barron",
        "mt newswires",
        "new york times",
        "nytimes",
        "axios",
        "fortune",
        "yahoo finance",
    ),
    SourceKind.COMMENTARY: (
        "motley fool",
        "fool.com",
        "seeking alpha",
        "seekingalpha",
        "simply wall st",
        "simplywall",
        "zacks",
        "benzinga",
        "tipranks",
        "insider monkey",
        "insidermonkey",
        "gurufocus",
        "investorplace",
        "investor's business daily",
        "investors.com",
        "thestreet",
        "24/7 wall st",
        "marketbeat",
        "stocktwits",
        "kiplinger",
    ),
}

# Wording that reports something as not yet confirmed.
UNCONFIRMED = re.compile(
    r"\b(reportedly|people familiar|familiar with the matter|sources (say|said)|"
    r"according to sources|said to be|in talks|rumou?rs?|rumou?red|speculation)\b",
    re.IGNORECASE,
)

# Headlines that explain a price move rather than report an event, e.g.
# "Why Acme Stock Is Soaring Today" or "Acme shares jump in premarket trading".
MOVE_WORDS = (
    r"(soar|surg|jump|plung|sink|sank|tumbl|rall|spik|skyrocket|crash|slid|slump|"
    r"climb|drop|fall|fell|ris|gain|pop|tank|rocket|mov)\w*"
)
MOVE_STORY = re.compile(
    rf"^why\b.*\b(stock|shares)\b|\b(stock|shares)\b(\s+\w+){{0,2}}\s+{MOVE_WORDS}\b.*"
    r"\b(today|premarket|pre-market|morning|monday|tuesday|wednesday|thursday|friday)\b|"
    r"\bstock is moving\b",
    re.IGNORECASE,
)
# "Acme shares jump after FDA approval" names its cause, so it reports an event.
NAMES_CAUSE = re.compile(r"\b(after|following|on news|on reports?|amid|post)\b", re.IGNORECASE)


class SourceLabel(BaseModel):
    kind: SourceKind
    publisher: str = ""
    unconfirmed: bool = False  # uses wording such as "reportedly" or "in talks"
    move_story: bool = False  # the headline explains a price move


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def kind_of(publisher: str, url: str = "") -> SourceKind:
    """The source kind from the publisher name, falling back to the link's host.

    Yahoo links all point at finance.yahoo.com, so the publisher decides first; web
    search results carry the host as their publisher.
    """
    for text in (publisher.lower().strip(), _host(url)):
        if not text:
            continue
        for kind, names in PUBLISHERS.items():
            if any(name in text for name in names):
                return kind
    return SourceKind.OTHER


def label(item: dict) -> SourceLabel:
    """Label one saved evidence item (a dict, as stored with each candidate)."""
    title = item.get("title") or ""
    words = f"{title} {item.get('summary') or ''}"
    publisher = item.get("publisher") or ""
    return SourceLabel(
        kind=kind_of(publisher, item.get("url") or ""),
        publisher=publisher,
        unconfirmed=bool(UNCONFIRMED.search(words)),
        move_story=bool(MOVE_STORY.search(title)) and not NAMES_CAUSE.search(title),
    )


def support_note(labels: list[SourceLabel]) -> str:
    """A caution about what the cited sources add up to, or "" when there is none."""
    if not labels:
        return ""
    if all(item.kind == SourceKind.COMMENTARY or item.move_story for item in labels):
        return (
            "Only commentary or price-move articles support this. They may describe "
            "the move rather than document a cause."
        )
    if all(item.unconfirmed for item in labels):
        return "Every cited source uses unconfirmed wording, such as a report of talks."
    if all(item.kind == SourceKind.COMPANY for item in labels):
        return "Only the company's own announcement is cited; no independent report yet."
    return ""
