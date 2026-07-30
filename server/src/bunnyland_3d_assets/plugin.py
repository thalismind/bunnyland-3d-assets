"""Bunnyland plugin entry point for disk-backed 3D assets."""

from __future__ import annotations

from bunnyland.plugins import DependencyContribution, Plugin, RuntimeContribution

from .assets import install_disk_asset_catalog, register_catalog_models

PLUGIN_ID = "bunnyland.3d-assets"
PLUGIN_VERSION = "0.1.0"


def plugin() -> Plugin:
    return Plugin(
        id=PLUGIN_ID,
        name="Bunnyland 3D Assets",
        version=PLUGIN_VERSION,
        default_enabled=True,
        dependencies=DependencyContribution(requires=("bunnyland.3d",)),
        runtime=RuntimeContribution(
            service_factories=(install_disk_asset_catalog,),
            integration_factories=(register_catalog_models,),
        ),
    )


def bunnyland_plugins() -> list[Plugin]:
    return [plugin()]


__all__ = ["PLUGIN_ID", "PLUGIN_VERSION", "bunnyland_plugins", "plugin"]
