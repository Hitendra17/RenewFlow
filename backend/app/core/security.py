import base64
import hashlib
import hmac
import json
import secrets
import time

from app.core.config import settings

ISSUER = "renewflow"


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters long")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = encoded.split("$", maxsplit=2)
        if scheme != "scrypt":
            return False
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=len(expected)
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def issue_access_token(user_id: str, role: str, customer_id: str | None = None) -> tuple[str, int]:
    now = int(time.time())
    ttl = settings.auth_token_ttl_minutes * 60
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(
        json.dumps(
            {
                "sub": user_id,
                "role": role,
                "customer_id": customer_id,
                "iss": ISSUER,
                "iat": now,
                "exp": now + ttl,
            },
            separators=(",", ":"),
        ).encode()
    )
    signed = f"{header}.{payload}"
    signature = hmac.new(
        settings.auth_token_secret.encode(), signed.encode(), hashlib.sha256
    ).digest()
    return f"{signed}.{_b64(signature)}", ttl


def decode_access_token(token: str) -> dict:
    try:
        header, payload, signature = token.split(".")
        signed = f"{header}.{payload}"
        expected = _b64(
            hmac.new(settings.auth_token_secret.encode(), signed.encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(signature, expected):
            raise ValueError("Bad token signature")
        header_data = json.loads(base64.urlsafe_b64decode(header + "=="))
        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
        if header_data.get("alg") != "HS256" or claims.get("iss") != ISSUER:
            raise ValueError("Unsupported token")
        if int(claims.get("exp", 0)) <= int(time.time()):
            raise ValueError("Expired token")
        return claims
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid or expired access token") from exc
