"""WebAuthn (py_webauthn) wrappers: enrol, use as the second step, or log in without a password.

User verification (PIN, fingerprint, screen lock) is required only for a login without a password;
enrolment and the second step accept a key without it (owning the key is the second factor).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, AuthenticatorTransport,
                                      PublicKeyCredentialDescriptor, ResidentKeyRequirement,
                                      UserVerificationRequirement)

from .store import Passkey

Use = Literal["alone", "second-step"]
TIMEOUT_MS = 120_000


@dataclass(frozen=True)
class Site:
    origin: str
    rp_id: str
    rp_name: str


@dataclass(frozen=True)
class NewPasskey:
    id: str
    public_key: str
    sign_count: int
    transports: list[str]


def _descriptor(p: Passkey) -> PublicKeyCredentialDescriptor:
    known = {t.value for t in AuthenticatorTransport}
    return PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.id),
                                         transports=[AuthenticatorTransport(t) for t in p.transports if t in known])


def registration_options(site: Site, user_handle: bytes, existing: list[Passkey]) -> tuple[str, bytes]:
    """(JSON for the browser, the challenge to keep on the server)."""
    options = generate_registration_options(
        rp_id=site.rp_id, rp_name=site.rp_name, user_id=user_handle, user_name="owner",
        user_display_name="hakkaGPT V2 test site",
        exclude_credentials=[_descriptor(p) for p in existing],
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.PREFERRED,
                                                               user_verification=UserVerificationRequirement.PREFERRED),
        timeout=TIMEOUT_MS)
    return options_to_json(options), options.challenge


def verify_registration(site: Site, challenge: bytes, credential: dict) -> NewPasskey | None:
    try:
        result = verify_registration_response(credential=credential, expected_challenge=challenge,
                                              expected_rp_id=site.rp_id, expected_origin=site.origin,
                                              require_user_verification=False)
    except (WebAuthnException, ValueError, TypeError, KeyError):
        return None
    transports = credential.get("response", {}).get("transports", []) if isinstance(credential, dict) else []
    return NewPasskey(id=bytes_to_base64url(result.credential_id),
                      public_key=bytes_to_base64url(result.credential_public_key),
                      sign_count=result.sign_count,
                      transports=[str(t) for t in transports if isinstance(t, str)][:8])


def login_options(site: Site, allow: list[Passkey], use: Use) -> tuple[str, bytes]:
    options = generate_authentication_options(
        rp_id=site.rp_id, allow_credentials=[_descriptor(p) for p in allow],
        user_verification=(UserVerificationRequirement.REQUIRED if use == "alone"
                           else UserVerificationRequirement.PREFERRED),
        timeout=TIMEOUT_MS)
    return options_to_json(options), options.challenge


def verify_login(site: Site, challenge: bytes, credential: dict, passkey: Passkey, use: Use) -> int | None:
    """The new signature counter when the answer is valid, else None."""
    try:
        result = verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=site.rp_id,
            expected_origin=site.origin, credential_public_key=base64url_to_bytes(passkey.public_key),
            credential_current_sign_count=passkey.sign_count,
            require_user_verification=use == "alone")  # py_webauthn defaults to False
    except (WebAuthnException, ValueError, TypeError, KeyError):
        return None
    return result.new_sign_count
