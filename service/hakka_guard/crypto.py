"""Password hashes, TOTP (RFC 6238) and random tokens. No secret is ever logged or returned."""
import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
TOTP_STEP, TOTP_DIGITS = 30, 6


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str) -> str:
    """`scrypt$N$r$p$salt$digest` (base64): the parameters travel with the hash."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P,
                            maxmem=128 * SCRYPT_N * SCRYPT_R * 2, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        n, r, p = int(n), int(r), int(p)
        expected = base64.b64decode(digest)
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=n, r=r, p=p,
                             maxmem=128 * n * r * 2, dklen=len(expected))
    except ValueError:
        return False
    return hmac.compare_digest(got, expected)


def new_token() -> str:
    """32 random bytes; the server keeps only `token_hash` of it."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def valid_totp_secret(secret: str) -> bool:
    try:
        return len(base64.b32decode(secret.upper(), casefold=True)) >= 10
    except ValueError:
        return False


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8), casefold=True)
    mac = hmac.new(key, struct.pack(">Q", step), "sha1").digest()
    offset = mac[-1] & 15
    value = (struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 10**TOTP_DIGITS
    return str(value).zfill(TOTP_DIGITS)


def matching_step(secret: str, code: str, now: float) -> int | None:
    """The step (now, one before or one after) this code belongs to; None when none. Spaces ignored."""
    digits = "".join(str(code).split())
    if len(digits) != TOTP_DIGITS or not digits.isdigit():
        return None
    current = int(now // TOTP_STEP)
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, step), digits):
            return step
    return None


def use_code(secret: str, last_step: int, code: str, now: float) -> int | None:
    """Login: the code matches and is newer than the last one used -> the new last step."""
    step = matching_step(secret, code, now)
    return step if step is not None and step > last_step else None


def otpauth_url(secret: str, issuer: str, account: str) -> str:
    label = f"{quote(issuer)}:{quote(account)}"
    return (f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
            f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}")
