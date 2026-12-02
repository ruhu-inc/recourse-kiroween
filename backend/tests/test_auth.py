"""Authentication: every token's signature is verified (Firebase Auth RS256 + test HS256)."""
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import auth
from app.core.config import Settings
from app.core.problem import Problem

PROJECT_ID = "recourse-test-project"
ISSUER = f"https://securetoken.google.com/{PROJECT_ID}"


def _now():
    return int(time.time())


def _settings(**kw) -> Settings:
    base = dict(
        environment="development",
        test_auth_secret="",
        firebase_project_id="",
        firebase_jwks_url="https://jwks.test",
        firebase_issuer="",
    )
    base.update(kw)
    return Settings(**base)


def _hs(sub, secret, **claims):
    return jwt.encode(
        {"sub": sub, "iat": _now(), "exp": _now() + 60, **claims},
        secret,
        algorithm="HS256",
    )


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
    await _rejects(
        token,
        _settings(environment="production", test_auth_secret=secret),
        "not configured",
    )


async def test_nothing_configured_fails_closed():
    await _rejects(_hs("alice", "s" * 32), _settings(), "not configured")


async def test_expired_test_token_rejected():
    secret = "s" * 32
    token = jwt.encode(
        {"sub": "a", "iat": _now() - 120, "exp": _now() - 60},
        secret,
        algorithm="HS256",
    )
    await _rejects(token, _settings(test_auth_secret=secret), "ExpiredSignature")


async def test_valid_test_token_accepted():
    secret = "s" * 32
    sub = await auth.verify_token(_hs("alice", secret), _settings(test_auth_secret=secret))
    assert sub == "alice"


@pytest.fixture
def firebase_keys(monkeypatch):
    """Local RSA key pair standing in for Firebase's public JWKS (no network)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    class _Key:
        def __init__(self, k):
            self.key = k

    class _Client:
        def get_signing_key_from_jwt(self, _token):
            return _Key(key.public_key())

    monkeypatch.setattr(auth, "_jwks_client", lambda _url: _Client())
    return key


def _firebase_token(key, **claims):
    payload = {
        "sub": "firebase_uid_1",
        "iss": ISSUER,
        "aud": PROJECT_ID,
        "iat": _now(),
        "exp": _now() + 60,
        "email": "ada@example.com",
        "email_verified": True,
    }
    payload.update(claims)
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k1"})


def _firebase_settings(**kw):
    return _settings(
        environment="production",
        firebase_project_id=PROJECT_ID,
        firebase_jwks_url="https://jwks.test",
        **kw,
    )


async def test_firebase_token_verified(firebase_keys):
    claims = await auth.verify_claims(_firebase_token(firebase_keys), _firebase_settings())
    assert claims["sub"] == "firebase_uid_1"
    assert auth.verified_email(claims) == "ada@example.com"


async def test_firebase_wrong_issuer_rejected(firebase_keys):
    await _rejects(
        _firebase_token(firebase_keys, iss="https://evil.test"),
        _firebase_settings(),
        "InvalidIssuer",
    )


async def test_firebase_wrong_audience_rejected(firebase_keys):
    await _rejects(
        _firebase_token(firebase_keys, aud="other-project"),
        _firebase_settings(),
        "InvalidAudience",
    )


async def test_firebase_token_signed_by_other_key_rejected(firebase_keys):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    await _rejects(_firebase_token(other), _firebase_settings(), "InvalidSignature")


async def test_hs256_not_accepted_when_only_firebase_configured(firebase_keys):
    await _rejects(_hs("victim", "s" * 32), _firebase_settings(), "unsupported token")
