from __future__ import annotations

import base64
import json
import os
import stat
import struct

import pytest
from bunnyland.core import WorldActor
from bunnyland.foundation.media.plugin import plugin as media_plugin
from bunnyland.plugins import apply_plugins
from bunnyland_3d import require_model_registry
from bunnyland_3d.plugin import plugin as plugin_3d

from bunnyland_3d_assets.assets import (
    ASSET_DIR_ENV,
    DiskAssetError,
    available_assets,
    build_disk_asset_catalog,
    install_disk_asset_catalog,
    register_catalog_models,
    require_disk_asset_catalog,
)
from bunnyland_3d_assets.plugin import PLUGIN_ID, bunnyland_plugins, plugin

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YA"
    "AAAASUVORK5CYII="
)


def _write_textured_gltf(root) -> None:
    model_dir = root / "furniture"
    model_dir.mkdir(parents=True)
    positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    texcoords = struct.pack("<6f", 0, 0, 1, 0, 0, 1)
    indices = struct.pack("<3H", 0, 1, 2)
    buffer = positions + texcoords + indices
    (model_dir / "chair.bin").write_bytes(buffer)
    (model_dir / "chair-base-color.png").write_bytes(_PNG)
    (model_dir / "chair.gltf").write_text(
        json.dumps(
            {
                "asset": {"version": "2.0"},
                "buffers": [{"uri": "chair.bin", "byteLength": len(buffer)}],
                "bufferViews": [
                    {"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
                    {
                        "buffer": 0,
                        "byteOffset": len(positions),
                        "byteLength": len(texcoords),
                    },
                    {
                        "buffer": 0,
                        "byteOffset": len(positions) + len(texcoords),
                        "byteLength": len(indices),
                    },
                ],
                "accessors": [
                    {
                        "bufferView": 0,
                        "componentType": 5126,
                        "count": 3,
                        "type": "VEC3",
                        "min": [0, 0, 0],
                        "max": [1, 1, 0],
                    },
                    {
                        "bufferView": 1,
                        "componentType": 5126,
                        "count": 3,
                        "type": "VEC2",
                    },
                    {
                        "bufferView": 2,
                        "componentType": 5123,
                        "count": 3,
                        "type": "SCALAR",
                    },
                ],
                "images": [{"uri": "chair-base-color.png"}],
                "textures": [{"source": 0}],
                "materials": [
                    {
                        "pbrMetallicRoughness": {
                            "baseColorTexture": {"index": 0},
                            "metallicFactor": 0,
                            "roughnessFactor": 1,
                        }
                    }
                ],
                "meshes": [
                    {
                        "primitives": [
                            {
                                "attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                                "indices": 2,
                                "material": 0,
                            }
                        ]
                    }
                ],
                "nodes": [{"name": "Chair", "mesh": 0}],
                "scenes": [{"nodes": [0]}],
                "scene": 0,
            }
        )
    )


def _glb_document(data: bytes) -> dict[str, object]:
    chunk_length, chunk_type = struct.unpack_from("<II", data, 12)
    assert chunk_type == 0x4E4F534A
    return json.loads(data[20 : 20 + chunk_length].decode().rstrip(" \0"))


def _glb_with_document(document: dict[str, object]) -> bytes:
    encoded = json.dumps(document, separators=(",", ":")).encode()
    encoded += b" " * (-len(encoded) % 4)
    length = 12 + 8 + len(encoded)
    return (
        b"glTF"
        + struct.pack("<II", 2, length)
        + struct.pack("<II", len(encoded), 0x4E4F534A)
        + encoded
    )


def test_catalogues_nested_models_in_stable_key_order_without_parsing_them(tmp_path):
    (tmp_path / "props").mkdir()
    (tmp_path / "props" / "z.glb").write_bytes(b"not read during discovery")
    (tmp_path / "a.gltf").write_text("{}")
    (tmp_path / "props" / "ignored.png").write_bytes(_PNG)

    catalog = build_disk_asset_catalog(tmp_path)

    assert catalog.available_assets == (
        "bunnyland.3d-assets/a",
        "bunnyland.3d-assets/props/z",
    )
    assert str(tmp_path) not in repr(catalog)


def test_plugin_registers_textured_gltf_as_immutable_glb(tmp_path, monkeypatch):
    pytest.importorskip("trimesh")
    asset_root = tmp_path / "assets"
    _write_textured_gltf(asset_root)
    monkeypatch.setenv(ASSET_DIR_ENV, str(asset_root))
    monkeypatch.setenv("BUNNYLAND_MEDIA_DIR", str(tmp_path / "media"))
    actor = WorldActor()

    apply_plugins([media_plugin(), plugin_3d(), plugin()], actor)

    registry = require_model_registry(actor)
    assert available_assets(actor) == ("bunnyland.3d-assets/furniture/chair",)
    manifest_asset = registry.manifest()["assets"]["bunnyland.3d-assets/furniture/chair"]
    stored = registry.media.read("models3d", manifest_asset["url"].rsplit("/", 1)[1])
    document = _glb_document(stored)
    assert stored[:4] == b"glTF"
    assert document["textures"] == [{"source": 0}]
    assert document["images"][0]["bufferView"] >= 0
    assert "uri" not in document["images"][0]
    assert str(asset_root) not in repr(registry.manifest())


def test_plugin_is_a_noop_without_asset_directory(monkeypatch):
    monkeypatch.delenv(ASSET_DIR_ENV, raising=False)
    actor = WorldActor()

    apply_plugins([media_plugin(), plugin_3d(), plugin()], actor)

    assert available_assets(actor) == ()
    assert not any(
        key.startswith(f"{PLUGIN_ID}/")
        for key in require_model_registry(actor).manifest()["assets"]
    )


@pytest.mark.parametrize("configured", ["missing", "model.gltf"])
def test_configured_asset_root_must_be_a_directory(tmp_path, configured):
    path = tmp_path / configured
    if path.suffix:
        path.write_text("{}")

    with pytest.raises(DiskAssetError, match="does not exist|not a directory"):
        build_disk_asset_catalog(path)


def test_invalid_or_duplicate_relative_keys_are_rejected(tmp_path):
    invalid_root = tmp_path / "invalid"
    invalid_root.mkdir()
    (invalid_root / "Fancy Chair.gltf").write_text("{}")
    with pytest.raises(DiskAssetError, match="model path segment"):
        build_disk_asset_catalog(invalid_root)

    duplicate_root = tmp_path / "duplicate"
    duplicate_root.mkdir()
    (duplicate_root / "chair.glb").write_bytes(b"")
    (duplicate_root / "chair.gltf").write_text("{}")
    with pytest.raises(DiskAssetError, match="produce the same asset key"):
        build_disk_asset_catalog(duplicate_root)


def test_catalog_rejects_symlinks_and_special_files(tmp_path):
    outside = tmp_path / "outside.gltf"
    outside.write_text("{}")
    symlink_root = tmp_path / "symlinks"
    symlink_root.mkdir()
    (symlink_root / "linked.gltf").symlink_to(outside)
    with pytest.raises(DiskAssetError, match="contains a symlink"):
        build_disk_asset_catalog(symlink_root)

    special_root = tmp_path / "special"
    special_root.mkdir()
    os.mkfifo(special_root / "asset-pipe")
    with pytest.raises(DiskAssetError, match="contains a special file"):
        build_disk_asset_catalog(special_root)

    directory = tmp_path / "directory"
    directory.mkdir()
    configured_symlink = tmp_path / "configured-symlink"
    configured_symlink.symlink_to(directory, target_is_directory=True)
    with pytest.raises(DiskAssetError, match="configured asset directory must not be a symlink"):
        build_disk_asset_catalog(configured_symlink)


@pytest.mark.parametrize("mutation", ["add", "replace", "chmod", "remove"])
def test_catalog_rejects_tree_changes_after_startup(tmp_path, mutation):
    model = tmp_path / "model.gltf"
    model.write_text("{}")
    replacement = tmp_path.parent / f"{tmp_path.name}-replacement.gltf"
    replacement.write_text("[]")
    catalog = build_disk_asset_catalog(tmp_path)
    assert catalog.available_assets == ("bunnyland.3d-assets/model",)

    if mutation == "add":
        (tmp_path / "late.gltf").write_text("{}")
    elif mutation == "replace":
        os.replace(replacement, model)
    elif mutation == "chmod":
        model.chmod(stat.S_IMODE(model.stat().st_mode) ^ stat.S_IXUSR)
    else:
        model.unlink()

    assert catalog.available_assets == ("bunnyland.3d-assets/model",)
    with pytest.raises(DiskAssetError, match="changed after startup enumeration"):
        catalog.verify_unchanged()
    with pytest.raises(DiskAssetError, match="changed after startup enumeration"):
        catalog.validate_models()


@pytest.mark.parametrize(
    ("reference", "reason"),
    [
        ("https://example.invalid/model.bin", "local asset-pack file"),
        ("data:application/octet-stream;base64,AA==", "refer to a file on disk"),
        ("../outside.bin", "escapes the startup asset catalogue"),
        ("missing.bin", "not in the startup asset catalogue"),
    ],
)
def test_gltf_rejects_non_catalogue_uris(tmp_path, reference, reason):
    asset_root = tmp_path / "assets"
    asset_root.mkdir()
    (asset_root / "model.gltf").write_text(
        json.dumps(
            {
                "asset": {"version": "2.0"},
                "buffers": [{"uri": reference, "byteLength": 1}],
            }
        )
    )
    (tmp_path / "outside.bin").write_bytes(b"\0")
    catalog = build_disk_asset_catalog(asset_root)

    with pytest.raises(DiskAssetError, match=reason):
        catalog.validate_models()


def test_glb_rejects_external_resources(tmp_path):
    (tmp_path / "model.glb").write_bytes(
        _glb_with_document(
            {
                "asset": {"version": "2.0"},
                "images": [{"uri": "texture.png"}],
            }
        )
    )
    (tmp_path / "texture.png").write_bytes(_PNG)
    catalog = build_disk_asset_catalog(tmp_path)

    with pytest.raises(DiskAssetError, match="GLB must embed all resources"):
        catalog.validate_models()


def test_environment_is_read_once_and_later_registration_has_no_path_input(tmp_path, monkeypatch):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "listed.gltf").write_text("{}")
    (second / "unlisted.gltf").write_text("{}")
    actor = WorldActor()
    monkeypatch.setenv(ASSET_DIR_ENV, str(first))

    install_disk_asset_catalog(actor)
    monkeypatch.setenv(ASSET_DIR_ENV, str(second))

    assert available_assets(actor) == ("bunnyland.3d-assets/listed",)
    assert require_disk_asset_catalog(actor).available_assets == available_assets(actor)
    assert register_catalog_models.__code__.co_argcount == 1


def test_catalog_must_be_installed_before_it_can_be_listed():
    with pytest.raises(RuntimeError, match="startup catalogue is not installed"):
        available_assets(WorldActor())


def test_plugin_contract_requires_3d_and_exports_entrypoint():
    definition = plugin()

    assert definition.id == PLUGIN_ID
    assert definition.default_enabled
    assert definition.dependencies.requires == ("bunnyland.3d",)
    assert definition.commands.action_handlers == ()
    assert definition.commands.action_definitions == ()
    assert definition.runtime.http == ()
    assert definition.runtime.mcp == ()
    assert definition.config.model is None
    assert definition.runtime.service_factories == (install_disk_asset_catalog,)
    assert definition.runtime.integration_factories == (register_catalog_models,)
    assert bunnyland_plugins() == [definition]
