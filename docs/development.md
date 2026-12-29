# Development

## Building the binaries

Prerequisites: Python 3.8+, `git`, `cmake` 3.15+, and a C++ toolchain (Xcode
Command Line Tools / GCC or Clang / Visual Studio with the C++ workload).
`ninja` is used if present. On Windows the CMake generator is left unset so it
follows whichever Visual Studio is actually installed.

```sh
python3 tools/build_binaries.py          # build for this machine
python3 tools/build_binaries.py --check-only   # re-verify bin/ without building
```

This clones libultrahdr at a pinned tag, builds it fully statically with
libjpeg-turbo compiled from source (`-DUHDR_BUILD_DEPS=ON`), and installs the
result into `bin/<platform>/`. Before installing anything it checks that the
binary links against nothing beyond system libraries and that it can actually
encode and probe a gain map — a `--help` check would sail straight past a
broken encoder.

Platform specifics the script handles for you:

- **macOS** builds `arm64` and `x86_64` and `lipo`s them into one universal
  binary, then re-signs it. This matters: `lipo` and `strip` discard the
  linker's ad-hoc signature, and arm64 macOS refuses to execute an unsigned
  binary — the add-on would die with an opaque `Killed: 9`.
- **Linux** produces a *fully* static binary — libultrahdr links `ultrahdr_app`
  with `-static` whenever `BUILD_SHARED_LIBS=OFF` — so there is no glibc version
  floor at all. This needs static glibc (`glibc-static` on RHEL-family,
  `libc6-dev` on Debian/Ubuntu); the build script checks for it up front rather
  than letting the link fail with `cannot find -lc`.
- **Windows** uses the static CRT, so no VC++ redistributable is needed. The
  CMake generator is intentionally not pinned to a Visual Studio version.

To produce a package covering every platform, let CI do it
([.github/workflows/build.yml](../.github/workflows/build.yml)) — it runs the
script on each runner, then tests and packages the collected binaries.

## Packaging

```sh
python3 tools/make_extension_zip.py                    # -> dist/*.zip
python3 tools/make_extension_zip.py --require-binaries # fail if any are missing
python3 tools/make_extension_zip.py --split-platforms  # one zip per platform
```

Blender's own `--command extension build` is used when a Blender executable can
be found, since it validates the manifest too; otherwise an equivalent
pure-Python writer takes over.

## Testing

```sh
blender --background --factory-startup --python tests/smoke_export.py
```

CI runs this on Blender 5.2 and 5.3. It renders a scene with a deliberately over-bright emitter, exports it through both
modes, and probes the results with the bundled binary. It also checks the two
pixel-plumbing bugs that are invisible in a normal-looking image: a missing
vertical flip (Blender's buffer is bottom-up, libultrahdr's is top-down) and
swapped fields in the RGBA1010102 packing. Exits non-zero on failure.

The test renders with Cycles on CPU on purpose. EEVEE needs a GPU context, and
on a headless machine without `libEGL` it does not fail gracefully — it aborts
the entire Blender process. Which engine produced the pixels is irrelevant to
the exporter, so the test stays runnable on a bare CI runner or render server.

To verify a file by hand:

```sh
bin/macos/ultrahdr_app -m 1 -j out.jpg -P          # print gain map metadata
bin/macos/ultrahdr_app -m 1 -j out.jpg -o 3 -O 3 -z decoded.raw
```

Then open `out.jpg` on an HDR display and confirm highlights push past paper
white, and in any SDR viewer to confirm the base image matches a plain Blender
JPEG export of the same frame.

## Layout

```
blender_manifest.toml   extension metadata (no bl_info; this is 5.x-only)
__init__.py             register/unregister
props.py                scene settings
prefs.py                add-on preferences, binary override, Check Encoder
pipeline.py             Blender -> temp SDR JPEG + temp HDR plane
encoder.py              binary discovery, argv construction, subprocess
ops.py                  the save dialog and the scripting operator
ui.py                   Image menu entry and Render Properties panel
bin/<platform>/         bundled ultrahdr_app
licenses/               license texts of the bundled binaries' components
tools/                  build and packaging scripts (excluded from the zip)
tests/                  headless test (excluded from the zip)
docs/                   documentation (excluded from the zip)
site/                   the project page (excluded from the zip)
```

## Package contents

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
`docs/`, `site/`, `.github/`, `*.md`, `build/` and `dist/`.

## Releasing

1. Raise `version` in `blender_manifest.toml` and merge it to `main`.
2. Push a tag `v<version>`. CI builds, tests and publishes the package.
3. Update the version and SHA-256 in `site/index.html`.
