# Package structure

What ships inside `ultrahdr_jpeg_export-<version>.zip`:

```
blender_manifest.toml
__init__.py
props.py
prefs.py
pipeline.py
encoder.py
ops.py
ui.py
LICENSE
NOTICE
licenses/
bin/
├── macos/
│   └── ultrahdr_app          universal2 (arm64 + x86_64), ad-hoc signed
├── linux-x64/
│   └── ultrahdr_app
├── linux-arm64/
│   └── ultrahdr_app
└── windows-x64/
    └── ultrahdr_app.exe
```

`encoder.platform_dir_name()` maps `platform.system()` / `platform.machine()`
onto those directory names. macOS gets a single universal binary; the other
platforms are per-architecture.

The executable bit is restored at runtime by `encoder._ensure_executable()`,
because Blender unpacks extensions with Python's `zipfile`, which drops
permission bits.

Also in the repository but **excluded from the zip** (see `[build]
paths_exclude_pattern` in `blender_manifest.toml`): `tools/`, `tests/`,
`.github/`, `*.md`, `build/` and `dist/`.
