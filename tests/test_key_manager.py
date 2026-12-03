"""
Unit tests for KeyManager rotation and failover cooldown.
"""

from app.key_manager import KeyManager


def test_key_manager_empty():
    km = KeyManager([])
    assert km.has_keys is False
    assert km.get_key() is None


def test_key_manager_round_robin():
    keys = ["AIzaSyKeyAlpha1111", "AIzaSyKeyBeta2222", "AIzaSyKeyGamma3333"]
    km = KeyManager(keys)
    assert km.total_keys == 3

    # Should cycle through alpha, beta, gamma, alpha
    assert km.get_key() == "AIzaSyKeyAlpha1111"
    assert km.get_key() == "AIzaSyKeyBeta2222"
    assert km.get_key() == "AIzaSyKeyGamma3333"
    assert km.get_key() == "AIzaSyKeyAlpha1111"


def test_key_manager_rate_limit_failover():
    keys = ["AIzaSyKey1111111", "AIzaSyKey2222222"]
    km = KeyManager(keys)

    # Key 1 gets marked as rate-limited
    km.mark_rate_limited("AIzaSyKey1111111", cooldown_seconds=120)

    # Next call should skip key-1 and return key-2
    assert km.get_key() == "AIzaSyKey2222222"
    # Successive calls should continue to return available key-2
    assert km.get_key() == "AIzaSyKey2222222"

    stats = km.get_stats()
    assert len(stats) == 2
    key1_stat = stats[0]
    assert key1_stat["available"] is False
    assert key1_stat["failure_count"] == 1
    assert key1_stat["cooldown_remaining_sec"] > 0
