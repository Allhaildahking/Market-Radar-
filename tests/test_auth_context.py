import pytest
from market_radar.auth_context import VerifiedPrincipal, require_verified_user_id


def test_user_identity_requires_verified_server_principal():
    assert require_verified_user_id(VerifiedPrincipal("user-a", True, True)) == "user-a"
    with pytest.raises(PermissionError):
        require_verified_user_id(VerifiedPrincipal("user-a", True, False))
    with pytest.raises(PermissionError):
        require_verified_user_id({"user_id": "user-a"})
