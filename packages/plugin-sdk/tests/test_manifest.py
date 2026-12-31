from lms_plugin_sdk.manifest import ExtensionPointSpec, PluginManifest


def test_manifest_parses() -> None:
    m = PluginManifest(
        id="hello-world", name="Hello World", version="1.0.0",
        extension_points=[ExtensionPointSpec(id="demo.echo", type="sync",
                                             handler="hello_world:echo", timeout_ms=1000)],
        permissions=["product:read"],
    )
    assert m.api_version == "1"
    assert m.extension_points[0].timeout_ms == 1000
