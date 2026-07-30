# Bunnyland 3D Assets

Out-of-tree Bunnyland plugin that publishes disk-backed glTF models through the
`bunnyland.3d` asset registry. Local buffer and image files referenced by a `.gltf`
document are validated by the 3D addon and embedded in its immutable GLB output.

## Asset directory

Set `BUNNYLAND_3D_ASSET_DIR` to a directory containing `.gltf` or `.glb` models:

```text
/srv/bunnyland/assets/
├── furniture/
│   ├── chair.gltf
│   ├── chair.bin
│   └── chair-base-color.png
└── lantern.glb
```

The relative model path becomes its registry key:

```text
bunnyland.3d-assets/furniture/chair
bunnyland.3d-assets/lantern
```

The plugin enumerates this logical-key listing once during startup, before model
conversion. The listing is immutable for the lifetime of the process and can be read
through `bunnyland_3d_assets.available_assets(actor)` without loading model geometry.
Registration later consumes the complete startup catalogue; it has no path or key
argument that a request handler could populate.

Directory and file names used in keys must be lowercase letters, digits, `.`, `_`, or
`-`, and each segment must begin with a letter or digit. Image and binary sidecars keep
their original names because they are resolved from the glTF document rather than
registered independently.

The plugin recursively discovers files in deterministic path order. A `.gltf` and `.glb`
with the same relative stem are rejected because they would produce the same logical key.
Remote, embedded-data, missing, and root-escaping glTF URIs are rejected. GLB files must
embed every resource.

## Security boundary

This package is a deployment-time asset provider, not an upload or browsing surface:

- The process environment is read once during startup. The plugin contributes no HTTP
  routes, commands, MCP tools, or player configuration.
- The complete directory tree is snapshotted at startup. Symlinks and special files are
  rejected; additions, replacements, permission changes, and removals abort registration.
- Player-visible data contains logical keys and content-addressed media URLs, never source
  paths. An unknown player-provided asset key cannot become a filesystem path or URL.
- glTF sidecars must be regular files inside the startup catalogue. Published GLBs are
  served from the 3D addon's content-addressed media namespace.

The configured directory is trusted administrator input and must be mounted read-only
and must not be writable by players, upload handlers, or other untrusted processes.
Changing an asset pack requires a server restart so a new catalogue can be built.

## Install and run

Install this package alongside Bunnyland and `bunnyland-3d`, mount the asset directory
read-only, and load the module:

```bash
export BUNNYLAND_3D_ASSET_DIR=/srv/bunnyland/assets
bunnyland serve --module bunnyland_3d_assets
```

The plugin is enabled by default once imported and requires `bunnyland.3d`. If the
environment variable is unset or blank, it registers no models. A configured path that
does not exist or is not a directory fails startup with a clear error.

Until `bunnyland-3d` has a registry release, package metadata pins that dependency to an
immutable commit in its public GitHub repository. Clean installs therefore require Git
and network access to GitHub.

## Development

Run the repository-owned aggregate gate:

```bash
scripts/check
```

The gate uses the committed lockfile, runs the focused tests and Ruff, builds the wheel,
and imports its plugin entry point from an isolated artifact environment. It does not use
adjacent source checkouts.
