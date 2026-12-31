import pytest
from lms_plugin_sdk.manifest import ExtensionPointSpec, PluginManifest
from lms_plugin_sdk.types import MAX_TIMEOUT_MS
from pydantic import ValidationError


def test_manifest_parses() -> None:
    m = PluginManifest(
        id="hello-world", name="Hello World", version="1.0.0",
        extension_points=[ExtensionPointSpec(id="demo.echo", type="sync",
                                             handler="hello_world:echo", timeout_ms=1000)],
        permissions=["product:read"],
    )
    assert m.api_version == "1"
    assert m.extension_points[0].timeout_ms == 1000


def test_timeout_ms_exceeds_max_rejected() -> None:
    with pytest.raises(ValidationError):
        ExtensionPointSpec(
            id="demo.echo", type="sync", handler="hello_world:echo",
            timeout_ms=MAX_TIMEOUT_MS + 1,
        )
