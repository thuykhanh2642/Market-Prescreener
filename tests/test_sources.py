import pytest

from market_screener.sources import SourceKind, kind_of, label, support_note


@pytest.mark.parametrize(
    ("publisher", "url", "kind"),
    [
        ("Business Wire", "https://finance.yahoo.com/news/acme.html", SourceKind.COMPANY),
        ("PR Newswire", "https://finance.yahoo.com/news/acme.html", SourceKind.COMPANY),
        ("GlobeNewswire", "https://finance.yahoo.com/news/acme.html", SourceKind.COMPANY),
        ("Reuters", "https://finance.yahoo.com/news/acme.html", SourceKind.NEWS),
        ("MT Newswires", "https://finance.yahoo.com/news/acme.html", SourceKind.NEWS),
        ("Associated Press Finance", "https://finance.yahoo.com/x", SourceKind.NEWS),
        ("Motley Fool", "https://finance.yahoo.com/news/acme.html", SourceKind.COMMENTARY),
        ("Simply Wall St.", "https://finance.yahoo.com/news/acme.html", SourceKind.COMMENTARY),
        # Web search results carry the host as their publisher.
        ("www.sec.gov", "https://www.sec.gov/Archives/acme-8k.htm", SourceKind.FILING),
        ("www.businesswire.com", "https://www.businesswire.com/news/acme", SourceKind.COMPANY),
        ("seekingalpha.com", "https://seekingalpha.com/news/acme", SourceKind.COMMENTARY),
        ("", "https://www.reuters.com/markets/acme", SourceKind.NEWS),
        ("Some Blog", "https://blog.example/acme", SourceKind.OTHER),
        ("", "", SourceKind.OTHER),
    ],
)
def test_kind_from_publisher_or_host(publisher, url, kind):
    assert kind_of(publisher, url) == kind


@pytest.mark.parametrize(
    ("title", "summary"),
    [
        ("Acme reportedly in talks to sell its chip unit", ""),
        ("Acme explores options", "People familiar with the matter said a deal is near."),
        ("Takeover rumours lift Acme", ""),
    ],
)
def test_unconfirmed_wording(title, summary):
    assert label({"title": title, "summary": summary, "url": "https://x.example"}).unconfirmed


def test_confirmed_wording_is_not_flagged():
    item = {"title": "Acme agrees to buy Beta for $2 billion", "summary": "The deal closes in Q2."}
    assert not label(item).unconfirmed


@pytest.mark.parametrize(
    ("title", "move_story"),
    [
        ("Why Acme Stock Is Soaring Today", True),
        ("Acme shares jump in premarket trading", True),
        ("Acme stock is moving: what to know", True),
        ("Acme shares jump after FDA approval", False),
        ("Why Acme stock soared following its earnings beat", False),
        ("Acme reports record quarterly revenue", False),
        ("Acme names new chief executive", False),
    ],
)
def test_price_move_headlines(title, move_story):
    assert label({"title": title}).move_story is move_story


def labels(*items):
    return [label(item) for item in items]


def test_support_note_flags_commentary_only():
    note = support_note(
        labels(
            {"title": "3 reasons to buy Acme", "publisher": "Motley Fool"},
            {"title": "Why Acme Stock Is Soaring Today", "publisher": "Reuters"},
        )
    )
    assert note.startswith("Only commentary or price-move articles")


def test_support_note_flags_rumours_and_company_only():
    rumour = labels({"title": "Acme reportedly in talks", "publisher": "Bloomberg"})
    assert "unconfirmed" in support_note(rumour)
    company = labels({"title": "Acme reports Q3 results", "publisher": "Business Wire"})
    assert "company's own announcement" in support_note(company)


def test_support_note_quiet_when_independently_reported():
    mixed = labels(
        {"title": "Acme reports Q3 results", "publisher": "Business Wire"},
        {"title": "Acme beats estimates", "publisher": "Reuters"},
    )
    assert support_note(mixed) == ""
    assert support_note([]) == ""
