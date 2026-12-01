"""Authentication (fix 6). Every token's signature is verified.
Reproduces the review's finding — an arbitrarily signed token could select
another user's subject — and confirms it now fails.
"""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import auth
from app.core.config import Settings
from app.core.problem import Problem

ISSUER = "https://clerk.example.test"
def _now():
    return int(time.time())
def _settings(**kw) -> Settings:
    base = dict(environment="development", test_auth_secret="", clerk_jwks_url="",
                clerk_issuer="", clerk_authorized_parties="")
    base.update(kw)
    return Settings(**base)
def _hs(sub, secret, **claims):
    return jwt.encode({"sub": sub, "iat": _now(), "exp": _now() + 60, **claims},
                      secret, algorithm="HS256")
async def _rejects(token, settings, match):
    with pytest.raises(Problem) as exc:
        await auth.verify_token(token, settings)
    assert exc.value.status_code == 401
    assert match in exc.value.detail["message"]
async def test_unsigned_token_rejected():
    """Reproduced exploit: an unsigned token could choose any subject."""
    token = jwt.encode({"sub": "victim", "exp": _now() + 60}, None, algorithm="none")
    await _rejects(token, _settings(test_auth_secret="s" * 32), "unsupported token")
async def test_token_signed_with_wrong_secret_rejected():
    token = _hs("victim", "attacker-chosen-secret-xxxxxxxxxxxxx")
    await _rejects(token, _settings(test_auth_secret="s" * 32), "invalid token")
async def test_test_tokens_refused_in_production():
    secret = "s" * 32
    token = _hs("alice", secret)
    await _rejects(token, _settings(environment="production", test_auth_secret=secret),
                   "not configured")
async def test_nothing_configured_fails_closed():
    await _rejects(_hs("alice", "s" * 32), _settings(), "not configured")
async def test_expired_test_token_rejected():
    secret = "s" * 32
    token = jwt.encode({"sub": "a", "iat": _now() - 120, "exp": _now() - 60}, secret,
                       algorithm="HS256")
    await _rejects(token, _settings(test_auth_secret=secret), "ExpiredSignature")
async def test_valid_test_token_accepted():
    secret = "s" * 32
    sub = await auth.verify_token(_hs("alice", secret), _settings(test_auth_secret=secret))
    assert sub == "alice"
@pytest.fixture
def clerk_keys(monkeypatch):
    """Local RSA key pair standing in for Clerk's JWKS (no network)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    class _Key:
        def __init__(self, k):
            self.key = k
    class _Client:
        def get_signing_key_from_jwt(self, _token):
            return _Key(key.public_key())
    monkeypatch.setattr(auth, "_jwks_client", lambda _url: _Client())
    return key
def _clerk_token(key, **claims):
    payload = {"sub": "user_clerk_1", "iss": ISSUER, "iat": _now(), "exp": _now() + 60,
               "azp": "https://app.recourse.test"}
    payload.update(claims)
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k1"})
def _clerk_settings(**kw):
    return _settings(environment="production", clerk_jwks_url="https://jwks.test",
                     clerk_issuer=ISSUER, **kw)
async def test_clerk_token_verified(clerk_keys):
    sub = await auth.verify_token(_clerk_token(clerk_keys), _clerk_settings())
    assert sub == "user_clerk_1"
async def test_clerk_wrong_issuer_rejected(clerk_keys):
    await _rejects(_clerk_token(clerk_keys, iss="https://evil.test"), _clerk_settings(),
                   "InvalidIssuer")
async def test_clerk_token_signed_by_other_key_rejected(clerk_keys):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    await _rejects(_clerk_token(other), _clerk_settings(), "InvalidSignature")
async def test_clerk_authorised_party_enforced(clerk_keys):
    settings = _clerk_settings(clerk_authorized_parties="https://app.recourse.test")
    assert await auth.verify_token(_clerk_token(clerk_keys), settings) == "user_clerk_1"
    await _rejects(_clerk_token(clerk_keys, azp="https://phish.test"), settings,
                   "unauthorised party")
async def test_hs256_not_accepted_when_only_clerk_configured(clerk_keys):
    await _rejects(_hs("victim", "s" * 32), _clerk_settings(), "unsupported token")
def _without_azp(key):
    payload = {"sub": "user_native_1", "iss": ISSUER, "iat": _now(), "exp": _now() + 60}
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k1"})
async def test_native_session_without_azp_refused_by_default(clerk_keys):
    settings = _clerk_settings(clerk_authorized_parties="https://app.recourse.test")
    await _rejects(_without_azp(clerk_keys), settings, "unauthorised party")
async def test_native_session_without_azp_accepted_when_allowed(clerk_keys):
    settings = _clerk_settings(clerk_authorized_parties="https://app.recourse.test",
                               clerk_allow_native_sessions=True)
    assert await auth.verify_token(_without_azp(clerk_keys), settings) == "user_native_1"
async def test_native_setting_keeps_checking_a_present_azp(clerk_keys):
    settings = _clerk_settings(clerk_authorized_parties="https://app.recourse.test",
                               clerk_allow_native_sessions=True)
    await _rejects(_clerk_token(clerk_keys, azp="https://phish.test"), settings,
                   "unauthorised party")
    await _rejects(_clerk_token(clerk_keys, azp=""), settings, "unauthorised party")
