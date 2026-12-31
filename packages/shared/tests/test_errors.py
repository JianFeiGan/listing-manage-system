from lms_shared.errors import ConflictError, NotFoundError, PermissionDeniedError


def test_error_codes_and_status() -> None:
    assert PermissionDeniedError("no").status_code == 403
    assert PermissionDeniedError("no").code == "PERMISSION_DENIED"
    assert NotFoundError("gone").status_code == 404
    assert ConflictError("dup").status_code == 409
    assert NotFoundError("gone").message == "gone"
