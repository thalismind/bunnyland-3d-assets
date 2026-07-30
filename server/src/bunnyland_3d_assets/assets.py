"""Enumerate a trusted disk asset pack and publish it through Bunnyland 3D."""

from __future__ import annotations

import json
import os
import re
import stat
import struct
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from bunnyland_3d import AssetSource, ModelAsset, register_models

ASSET_DIR_ENV = "BUNNYLAND_3D_ASSET_DIR"
ASSET_OWNER = "bunnyland.3d-assets"
CATALOG_ATTRIBUTE = "disk_asset_catalog"
_MODEL_EXTENSIONS = frozenset({".glb", ".gltf"})
_KEY_SEGMENT = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_GLB_JSON_CHUNK = 0x4E4F534A


class DiskAssetError(ValueError):
    """The administrator-configured disk asset pack is unsafe or inconsistent."""


@dataclass(frozen=True)
class _TreeEntry:
    relative_path: Path
    mode: int
    device: int
    inode: int
    size: int
    modified_ns: int


@dataclass(frozen=True)
class _CatalogModel:
    key: str
    relative_path: Path


@dataclass(frozen=True, repr=False)
class DiskAssetCatalog:
    """Immutable startup enumeration of the only models this plugin may publish."""

    available_assets: tuple[str, ...]
    _root: Path | None
    _tree: tuple[_TreeEntry, ...]
    _models: tuple[_CatalogModel, ...]

    @classmethod
    def empty(cls) -> DiskAssetCatalog:
        return cls(available_assets=(), _root=None, _tree=(), _models=())

    def verify_unchanged(self) -> None:
        """Reject additions, replacements, permission changes, and symlinks after startup."""

        if self._root is None:
            return
        if _snapshot_tree(self._root) != self._tree:
            raise DiskAssetError("asset directory changed after startup enumeration")

    def __repr__(self) -> str:
        return f"DiskAssetCatalog(available_assets={self.available_assets!r})"

    def validate_models(self) -> None:
        """Validate model metadata and local references without converting geometry."""

        if self._root is None:
            return
        self.verify_unchanged()
        for model in self._models:
            _validate_model_document(self._root, model.relative_path)
        self.verify_unchanged()

    def _model_assets(self) -> tuple[ModelAsset, ...]:
        """Build declarations only from the immutable startup catalogue."""

        if self._root is None:
            return ()
        self.validate_models()
        return tuple(
            ModelAsset(
                key=model.key,
                source=AssetSource(self._root, model.relative_path),
            )
            for model in self._models
        )


def _tree_entry(root: Path, path: Path) -> _TreeEntry:
    try:
        details = path.lstat()
    except OSError as exc:
        raise DiskAssetError("asset directory changed during startup enumeration") from exc
    relative = Path(".") if path == root else path.relative_to(root)
    if stat.S_ISLNK(details.st_mode):
        raise DiskAssetError(f"asset directory contains a symlink: {relative}")
    if not (stat.S_ISDIR(details.st_mode) or stat.S_ISREG(details.st_mode)):
        raise DiskAssetError(f"asset directory contains a special file: {relative}")
    return _TreeEntry(
        relative_path=relative,
        mode=details.st_mode,
        device=details.st_dev,
        inode=details.st_ino,
        size=details.st_size,
        modified_ns=details.st_mtime_ns,
    )


def _snapshot_tree(root: Path) -> tuple[_TreeEntry, ...]:
    entries = [_tree_entry(root, root)]
    try:
        paths = sorted(root.rglob("*"), key=lambda path: path.relative_to(root).as_posix())
    except OSError as exc:
        raise DiskAssetError("could not enumerate asset directory") from exc
    entries.extend(_tree_entry(root, path) for path in paths)
    return tuple(entries)


def _model_key(relative: Path) -> str:
    without_extension = relative.with_suffix("")
    invalid = next(
        (part for part in without_extension.parts if not _KEY_SEGMENT.fullmatch(part)),
        None,
    )
    if invalid is not None:
        raise DiskAssetError(
            f"model path segment {invalid!r} must begin with a lowercase letter or digit "
            "and contain only lowercase letters, digits, '.', '_', or '-'"
        )
    return f"{ASSET_OWNER}/{without_extension.as_posix()}"


def build_disk_asset_catalog(root: str | Path) -> DiskAssetCatalog:
    """Enumerate allowed model keys without parsing or converting model contents."""

    configured_root = Path(root)
    try:
        configured_details = configured_root.lstat()
    except FileNotFoundError as exc:
        raise DiskAssetError(f"asset directory does not exist: {root}") from exc
    except OSError as exc:
        raise DiskAssetError(f"could not inspect asset directory: {root}") from exc
    if stat.S_ISLNK(configured_details.st_mode):
        raise DiskAssetError("configured asset directory must not be a symlink")
    if not stat.S_ISDIR(configured_details.st_mode):
        raise DiskAssetError(f"asset path is not a directory: {root}")

    asset_root = configured_root.resolve()
    tree = _snapshot_tree(asset_root)
    models: list[_CatalogModel] = []
    keys: dict[str, Path] = {}
    for entry in tree:
        relative = entry.relative_path
        if not stat.S_ISREG(entry.mode) or relative.suffix.lower() not in _MODEL_EXTENSIONS:
            continue
        key = _model_key(relative)
        previous = keys.get(key)
        if previous is not None:
            raise DiskAssetError(
                f"models {previous} and {relative} produce the same asset key: {key}"
            )
        keys[key] = relative
        models.append(_CatalogModel(key=key, relative_path=relative))

    catalog = DiskAssetCatalog(
        available_assets=tuple(model.key for model in models),
        _root=asset_root,
        _tree=tree,
        _models=tuple(models),
    )
    catalog.verify_unchanged()
    return catalog


def _document_uris(value: object) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(uri for item in value for uri in _document_uris(item))
    if not isinstance(value, dict):
        return ()
    uris: list[str] = []
    for key, item in value.items():
        if key == "uri":
            if not isinstance(item, str):
                raise DiskAssetError("model URI must be a string")
            if item:
                uris.append(item)
        else:
            uris.extend(_document_uris(item))
    return tuple(uris)


def _gltf_document(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DiskAssetError(f"invalid glTF document: {path.name}") from exc


def _glb_document(path: Path) -> object:
    try:
        with path.open("rb") as model:
            header = model.read(20)
            if len(header) != 20 or header[:4] != b"glTF":
                raise DiskAssetError(f"invalid GLB document: {path.name}")
            version, total_length = struct.unpack_from("<II", header, 4)
            chunk_length, chunk_type = struct.unpack_from("<II", header, 12)
            if version != 2 or chunk_type != _GLB_JSON_CHUNK:
                raise DiskAssetError(f"invalid GLB document: {path.name}")
            if total_length != path.stat().st_size or 20 + chunk_length > total_length:
                raise DiskAssetError(f"invalid GLB document: {path.name}")
            encoded = header[20:] + model.read(chunk_length)
        return json.loads(encoded.decode("utf-8").rstrip(" \0"))
    except DiskAssetError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, struct.error) as exc:
        raise DiskAssetError(f"invalid GLB document: {path.name}") from exc


def _validate_local_uri(root: Path, model_path: Path, reference: str) -> None:
    parsed = urlparse(reference)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        raise DiskAssetError(f"model URI must name a local asset-pack file: {reference}")
    candidate = (model_path.parent / unquote(parsed.path)).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise DiskAssetError(f"model URI escapes the startup asset catalogue: {reference}") from exc
    try:
        details = candidate.lstat()
    except FileNotFoundError as exc:
        raise DiskAssetError(
            f"model URI is not in the startup asset catalogue: {reference}"
        ) from exc
    if stat.S_ISLNK(details.st_mode) or not stat.S_ISREG(details.st_mode):
        raise DiskAssetError(f"model URI is not a regular asset-pack file: {reference}")


def _validate_model_document(root: Path, relative: Path) -> None:
    path = root / relative
    document = _gltf_document(path) if relative.suffix.lower() == ".gltf" else _glb_document(path)
    uris = _document_uris(document)
    if relative.suffix.lower() == ".glb" and uris:
        raise DiskAssetError(f"GLB must embed all resources: {relative}")
    for reference in uris:
        if reference.startswith("data:"):
            raise DiskAssetError(f"glTF URI must refer to a file on disk: {reference[:32]}")
        _validate_local_uri(root, path, reference)


def install_disk_asset_catalog(actor) -> None:
    """Read administrator configuration once and attach its immutable startup listing."""

    configured_root = os.environ.get(ASSET_DIR_ENV, "").strip()
    catalog = (
        build_disk_asset_catalog(configured_root)
        if configured_root
        else DiskAssetCatalog.empty()
    )
    setattr(actor, CATALOG_ATTRIBUTE, catalog)


def require_disk_asset_catalog(actor) -> DiskAssetCatalog:
    catalog = getattr(actor, CATALOG_ATTRIBUTE, None)
    if not isinstance(catalog, DiskAssetCatalog):
        raise RuntimeError("bunnyland.3d-assets startup catalogue is not installed")
    return catalog


def available_assets(actor) -> tuple[str, ...]:
    """Return the startup-enumerated logical keys without exposing filesystem paths."""

    return require_disk_asset_catalog(actor).available_assets


def register_catalog_models(actor) -> None:
    """Convert exactly the startup-enumerated models; never accept a path or user key."""

    catalog = require_disk_asset_catalog(actor)
    declarations = catalog._model_assets()
    if declarations:
        register_models(actor, ASSET_OWNER, declarations)
    catalog.verify_unchanged()


__all__ = [
    "ASSET_DIR_ENV",
    "ASSET_OWNER",
    "DiskAssetCatalog",
    "DiskAssetError",
    "available_assets",
    "build_disk_asset_catalog",
    "install_disk_asset_catalog",
    "register_catalog_models",
    "require_disk_asset_catalog",
]
