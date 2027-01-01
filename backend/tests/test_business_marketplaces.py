"""Marketplace integration tests stay offline and never use retailer credentials."""
from datetime import timedelta

import pytest

from backend.app.api.routes import business_marketplaces as routes


def test_provider_validation_and_state_hash():
    assert routes._provider("Etsy") == "etsy"
    assert routes._provider("EBAY") == "ebay"
    assert routes._hash_state("same") == routes._hash_state("same")
    assert routes._hash_state("same") != routes._hash_state("different")
    with pytest.raises(Exception):
        routes._provider("shopify")


def test_oauth_redirect_requires_https(monkeypatch):
    monkeypatch.delenv("BAMBUDDY_MARKETPLACE_REDIRECT_URI", raising=False)
    with pytest.raises(Exception):
        routes._redirect()


def test_oauth_state_is_short_lived(monkeypatch):
    monkeypatch.setenv("BAMBUDDY_MARKETPLACE_REDIRECT_URI", "https://example.test/oauth/callback")
    assert routes.STATE_TTL <= timedelta(minutes=10)
    assert routes._redirect().startswith("https://")
