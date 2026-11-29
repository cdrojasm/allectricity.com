import hashlib
import time
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from cryptography.fernet import Fernet
from google.auth.transport.requests import Request
from google.auth.exceptions import GoogleAuthError
from google.oauth2 import id_token

from src.domain.identity import ServiceError


def _kid_for(secret: str) -> str:
    return "k" + hashlib.sha256(secret.encode()).hexdigest()[:8]


class HS256Tokens:
    """Access tokens signed with HS256 and a rotating key ring.

    Keys: `settings.jwt_secrets` ("kid:secret", the first signs) and the legacy `settings.jwt_secret`
    (signs only when the ring is empty, always verifies). Tokens carry a `kid` header; tokens without one
    (issued before this change) are tried against every key, so rotation needs no forced logout.
    Rotation: prepend the new key, deploy, keep the old one for `access_seconds`, then drop it.

    Planned move to asymmetric signing (not enabled): add an `ALGORITHMS` entry for EdDSA/RS256 with a
    private signing key per kid and a JWKS-style public verification set; verification already pins the
    algorithm list and selects the key by `kid`, so only key loading and `jwt.encode` change.
    """

    ALGORITHM = "HS256"

    def __init__(self, settings):
        self.settings = settings
        ring = []
        for entry in getattr(settings, "jwt_secrets", ()) or ():
            kid, _, secret = entry.partition(":")
            ring.append((kid, secret))
        legacy = (_kid_for(settings.jwt_secret), settings.jwt_secret)
        self.signing_key = ring[0] if ring else legacy
        self.keys = dict(ring)
        self.keys.setdefault(legacy[0], legacy[1])

    def issue(self, subject: str, session_id: str, kind: str) -> str:
        now = int(time.time())
        kid, secret = self.signing_key
        return jwt.encode(
            {
                "sub": subject,
                "sid": session_id,
                "kind": kind,
                "token_use": "access",
                "jti": str(uuid4()),
                "iat": now,
                "nbf": now,
                "exp": now + self.settings.access_seconds,
                "iss": self.settings.issuer,
                "aud": self.settings.audience,
            },
            secret,
            algorithm=self.ALGORITHM,
            headers={"kid": kid},
        )

    def _candidates(self, token):
        header = jwt.get_unverified_header(token)
        if header.get("alg") != self.ALGORITHM:
            raise ValueError()
        kid = header.get("kid")
        if kid is None:
            return list(self.keys.values())
        if not isinstance(kid, str) or kid not in self.keys:
            raise ValueError()
        return [self.keys[kid]]

    def verify(self, token: str) -> dict:
        try:
            claims = None
            for secret in self._candidates(token):
                try:
                    claims = jwt.decode(
                        token,
                        secret,
                        algorithms=[self.ALGORITHM],
                        issuer=self.settings.issuer,
                        audience=self.settings.audience,
                        options={
                            "require": [
                                "sub",
                                "sid",
                                "jti",
                                "iat",
                                "nbf",
                                "exp",
                                "iss",
                                "aud",
                                "token_use",
                                "kind",
                            ]
                        },
                    )
                    break
                except jwt.InvalidSignatureError:
                    continue
            if claims is None:
                raise ValueError()
            if claims["token_use"] != "access" or claims["kind"] not in {
                "human",
                "m2m",
            }:
                raise ValueError()
            if any(
                not isinstance(claims[k], str) or not claims[k]
                for k in ("sub", "sid", "jti")
            ):
                raise ValueError()
            return claims
        except (jwt.InvalidTokenError, ValueError, TypeError) as exc:
            raise ServiceError(401, "Invalid or expired access token") from exc


class ArgonPasswords:
    def __init__(self):
        self.hasher = PasswordHasher()

    def hash(self, password):
        return self.hasher.hash(password)

    def verify(self, encoded, password):
        try:
            return self.hasher.verify(encoded, password)
        except (VerificationError, InvalidHashError):
            return False


class FernetMessages:
    def __init__(self, key):
        self.cipher = Fernet(key.encode())

    def encrypt(self, value):
        return self.cipher.encrypt(value.encode()).decode()

    def decrypt(self, value):
        return self.cipher.decrypt(value.encode()).decode()


class GoogleIdentity:
    def __init__(self, client_id):
        self.client_id = client_id

    def verify(self, token):
        if not self.client_id:
            raise ServiceError(503, "Google identity provider is not configured")
        try:
            claims = id_token.verify_oauth2_token(token, Request(), self.client_id)
            if not claims.get("sub") or claims.get("email_verified") is not True:
                raise ValueError()
            if claims.get("azp", self.client_id) != self.client_id:
                raise ValueError()
            return {
                "subject": claims["sub"],
                "issuer": "https://accounts.google.com",
                "email": claims["email"].strip().lower(),
                "name": claims.get("name", ""),
                "picture": claims.get("picture"),
                "email_verified": True,
            }
        except (ValueError, KeyError) as exc:
            raise ServiceError(401, "Invalid Google identity token") from exc
        except GoogleAuthError as exc:
            raise ServiceError(503, "Google identity service unavailable") from exc
