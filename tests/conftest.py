import pytest

from market_screener import pipeline
from tests.test_pipeline import NOW


@pytest.fixture(autouse=True)
def scan_clock(monkeypatch):
    """News is gathered as of a scan's price time, and test scans are priced at NOW.

    Research in tests therefore runs at NOW too, as it would right after a real scan;
    tests about late research move this clock on.
    """
    monkeypatch.setattr(pipeline, "utcnow", lambda: NOW)
