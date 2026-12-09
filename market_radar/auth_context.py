"""Authentication boundary helpers for user-owned Market Radar records."""
from dataclasses import dataclass


@dataclass(frozen=True)
class VerifiedPrincipal:
    subject: str
    authenticated: bool
    verified: bool


def require_verified_user_id(principal: VerifiedPrincipal) -> str:
    """Return a user key only from a verified server-side auth principal."""
    if not isinstance(principal, VerifiedPrincipal):
        raise PermissionError("verified authentication principal required")
    if not principal.authenticated or not principal.verified or not principal.subject.strip():
        raise PermissionError("authenticated, verified user required")
    return principal.subject
