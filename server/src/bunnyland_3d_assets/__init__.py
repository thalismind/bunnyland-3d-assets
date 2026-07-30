"""Disk-backed asset-pack integration for Bunnyland 3D."""

from .assets import (
    ASSET_DIR_ENV,
    DiskAssetCatalog,
    DiskAssetError,
    available_assets,
    build_disk_asset_catalog,
    install_disk_asset_catalog,
    register_catalog_models,
    require_disk_asset_catalog,
)
from .plugin import PLUGIN_ID, PLUGIN_VERSION, bunnyland_plugins, plugin

__all__ = [
    "ASSET_DIR_ENV",
    "PLUGIN_ID",
    "PLUGIN_VERSION",
    "DiskAssetCatalog",
    "DiskAssetError",
    "available_assets",
    "build_disk_asset_catalog",
    "bunnyland_plugins",
    "install_disk_asset_catalog",
    "plugin",
    "register_catalog_models",
    "require_disk_asset_catalog",
]
