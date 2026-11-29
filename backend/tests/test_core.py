"""Geohash, security helpers, accounts / consent / privacy."""
import pytest

from app import geo, security
from app.services import accounts
from conftest import NOW


def test_geohash_known_value_and_roundtrip():
    assert geo.encode(57.64911, 10.40744, 11) == "u4pruydqqvj"   # reference value from the geohash spec
    gh = geo.encode(23.8103, 90.4125, 5)
    la0, la1, lo0, lo1 = geo.bbox(gh)
    assert la0 <= 23.8103 <= la1 and lo0 <= 90.4125 <= lo1
    assert len(gh) == 5 and geo.is_valid(gh) and not geo.is_valid("a!")


def test_geohash_neighbors_are_adjacent_cells():
    gh = geo.encode(23.8103, 90.4125, 5)
    ns = geo.neighbors(gh)
    assert len(ns) == 8 and gh not in ns
    for n in ns:
        assert len(n) == 5


def test_coarsen_never_adds_precision():
    assert geo.coarsen("wh0r2abcd", 5) == "wh0r2"
    assert geo.coarsen("wh0", 5) == "wh0"


def test_password_hash_roundtrip():
    h = security.hash_password("s3cret-pass")
    assert security.verify_password("s3cret-pass", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("x", "garbage")


def test_token_roundtrip_expiry_and_tamper():
    t = security.make_token(7, "k", 100, now=1000)
    assert security.parse_token(t, "k", now=1050) == 7
    assert security.parse_token(t, "k", now=1200) is None          # expired
    assert security.parse_token(t, "other", now=1050) is None      # wrong secret
    assert security.parse_token(t[:-2] + "xx", "k", now=1050) is None
    assert security.parse_token("nonsense", "k") is None


def test_identifier_normalization():
    assert security.normalize_identifier(" Me@Example.COM ") == ("me@example.com", "email")
    assert security.normalize_identifier("01712-345678") == ("+8801712345678", "phone")
    assert security.normalize_identifier("+8801712345678") == ("+8801712345678", "phone")
    assert security.normalize_identifier("০১৭১২৩৪৫৬৭৮") == ("+8801712345678", "phone")  # Bangla digits
    for bad in ("12345", "01212345678", "not-an-id"):
        with pytest.raises(ValueError):
            security.normalize_identifier(bad)


def test_rate_limiter_sliding_window():
    rl = security.RateLimiter()
    assert all(rl.allow("a", 3, 10, now=t) for t in (0, 1, 2))
    assert not rl.allow("a", 3, 10, now=3)
    assert rl.allow("a", 3, 10, now=11)       # oldest hit left the window
    assert rl.allow("b", 3, 10, now=3)        # other keys are independent


def test_signup_requires_consent_and_stores_only_coarse_location(conn):
    with pytest.raises(ValueError, match="consent_required"):
        accounts.signup(conn, identifier="a@b.co", password="password1", consent=False, geohash="wh0r2", language="bn", now=NOW)
    u = accounts.signup(conn, identifier="a@b.co", password="password1", consent=True,
                        geohash="wh0r2kx9z1q", language="bn", now=NOW)
    assert u["geohash"] == "wh0r2"                      # truncated to ~5 km
    assert u["consent_version"] and u["consent_at"] == NOW
    assert "password1" not in u["password_hash"]


def test_signup_validation_and_login(conn):
    with pytest.raises(ValueError, match="weak_password"):
        accounts.signup(conn, identifier="a@b.co", password="short", consent=True, geohash="wh0r2", language="bn", now=NOW)
    with pytest.raises(ValueError, match="invalid_identifier"):
        accounts.signup(conn, identifier="bad", password="password1", consent=True, geohash="wh0r2", language="bn", now=NOW)
    with pytest.raises(ValueError, match="invalid_geohash"):
        accounts.signup(conn, identifier="a@b.co", password="password1", consent=True, geohash="!!!", language="bn", now=NOW)
    accounts.signup(conn, identifier="a@b.co", password="password1", consent=True, geohash="wh0r2", language="bn", now=NOW)
    with pytest.raises(ValueError, match="already_registered"):
        accounts.signup(conn, identifier="A@B.co", password="password1", consent=True, geohash="wh0r2", language="bn", now=NOW)
    assert accounts.login(conn, "a@b.co", "password1") is not None
    assert accounts.login(conn, "a@b.co", "wrong-pass") is None
    assert accounts.login(conn, "nobody@x.co", "password1") is None


def test_public_user_hides_password_hash(conn):
    u = accounts.signup(conn, identifier="a@b.co", password="password1", consent=True, geohash="wh0r2", language="bn", now=NOW)
    assert "password_hash" not in accounts.public_user(u)
