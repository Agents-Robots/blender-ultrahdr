# UltraHDR JPEG Export

A self-contained Blender 5.x extension that saves renders and images as
[Ultra HDR](https://developer.android.com/media/platform/hdr-image-format) JPEGs
— an ordinary JPEG carrying an embedded gain map, so it looks like a normal
image in any viewer and shows full HDR in Chrome, Safari, macOS Preview, Google
Photos and modern phones.

Blender 5.0 added the `Rec.2100-PQ` / `Rec.2100-HLG` displays and HDR view
transforms, so it can *show* HDR — but it cannot write a gain-map still. This
extension fills that gap. It bundles its own `ultrahdr_app` binary built from
[google/libultrahdr](https://github.com/google/libultrahdr); no distribution
package provides current UltraHDR encoding (libvips in apt, for instance, is
compiled without libultrahdr entirely), so the binaries are built from source by
[tools/build_binaries.py](tools/build_binaries.py).

## How it works

The interesting part is where the two images in an UltraHDR file come from.
Both are graded by Blender, not by libultrahdr:

| Intent | Produced by | Passed to `ultrahdr_app` as |
|---|---|---|
| SDR base | your normal view transform (AgX / ACES / Filmic) → JPEG | `-i sdr.jpg -c 0` |
| HDR rendition | the `Rec.2100-HLG` display + an HDR view → 16-bit PNG → packed RGBA1010102 | `-p hdr.raw -a 5 -t 1 -C 2 -R 1` |

libultrahdr then only computes the gain map between them; it embeds the SDR JPEG
without recompressing it, so the base image's entropy-coded scan survives
unchanged (libultrahdr adds its own APP2 segments around it and drops Exif). The
upshot: an SDR viewer shows exactly the pixels Blender would normally export,
and the HDR rendition follows Blender's HDR view, limited to the colour gamut of
the base image (see *Gain map metadata* below). Handing libultrahdr raw
linear pixels instead — the obvious approach — makes it derive the SDR base with
its own tone mapper, which looks nothing like your viewport.

The **Auto (Linear)** mode does exactly that, for anyone who wants it. Note that
libultrahdr reads linear input as SDR-white-relative: `1.0` is 203 nits and
values clip at `10000/203 ≈ 49.26`, which is what the *SDR White* setting
rescales against.

### Why HLG and not PQ

Blender's HDR views are HLG-native — `AgX - HDR 1000 nits` resolves to the view
transform `AgX Rec.2100-HLG - HDR 1000 nits (P3 D65)` — so routing through the
PQ display only added a conversion.

It also matters for compatibility. With a PQ intent, libultrahdr tags the *gain
map* with a ~30 KB PQ monitor ICC profile, because PQ's transfer curve has to be
stored as a sampled LUT. macOS ImageIO rejects the file over it, so Finder,
Preview and Quick Look refuse to open the image at all — while more forgiving
decoders like Chrome show it fine, which makes the problem easy to miss. The
bundled encoder attaches no profile to the gain map, but an ISO 21496-1-only
`ultrahdr_app` does, and its HLG profile is a 944-byte parametric curve. `tests/smoke_export.py` guards against a
regression here, and on macOS additionally checks the file with `sips`.

### Gain map metadata

The gain map is described twice, with the same values: as ISO 21496-1, and as
XMP (the `hdrgm:` namespace of Adobe Gain Map and Android Ultra HDR v1). Readers
that predate ISO 21496-1, such as Android 14 and earlier, understand only the XMP
form and would otherwise show SDR. (libultrahdr's own decoder is no such reader:
1.1.1 and 1.2.0 fail on any file with a current ISO 21496-1 block.)

XMP cannot express everything ISO 21496-1 can, so carrying both has a small cost:
the gain map is computed in the base image's gamut rather than in Rec.2100, and
its three channels share one value range. HDR colours outside the base gamut are
clipped to it; set the scene's display to `Display P3` for a wider base.

This is compiled into the bundled binary (`-DUHDR_WRITE_XMP=ON`, off by default
upstream). An `ultrahdr_app` of your own, set in the add-on preferences, writes
whatever it was built for.

## Installing

Grab `ultrahdr_jpeg_export-*.zip` from the releases page, then in Blender:
**Edit ▸ Preferences ▸ Add-ons ▸ ⌄ ▸ Install from Disk…**

Open the add-on's preferences and press **Check Encoder** to confirm the
bundled binary resolves and runs on your machine.

Requires Blender 5.0 or newer — the HDR display transforms this depends on do
not exist in 4.x.

## Using it

**Image Editor ▸ Image ▸ Save as UltraHDR…** opens a file browser with the export
settings in its sidebar. It saves whatever the editor shows: a render, or any
image, so you can convert an existing `.exr` without rendering.

**Render Properties ▸ UltraHDR** holds the same settings, stored with the scene,
and a button that opens the same dialog for the current render (F12).

UltraHDR is not in the format list of Blender's own *Save As* because that list
is fixed and add-ons cannot extend it.

Scripts can call `bpy.ops.uhdr.save_as(filepath=...)`, or `bpy.ops.uhdr.export()`
to write to the scene's `uhdr_settings.output_path` and `file_name`. Both
overwrite without asking.

Settings worth knowing:

- **HDR View** — the view transform for the HDR rendition, applied on the
  `Rec.2100-HLG` display. `AgX - HDR 1000 nits` matches Blender's default look.
  The ACES views are there for ACES pipelines. `Standard` applies no tone
  mapping and will clip hard. Pick **Custom…** to name a view from your own
  OCIO configuration. Only 1000-nit variants exist: HLG is a relative system
  normalised to a 1000-nit reference display.
- **SDR Quality** — JPEG quality of the base image.
- **Gain Map: Quality** / **Downsample** — the gain map is a second
  JPEG inside the file. Downsampling it shrinks the output at the cost of
  highlight detail; `1` keeps it full resolution.
- **Gain Map: Multi-Channel** — a separate gain map per channel. Disable for a
  smaller, single-channel map.

If your scene's display device is itself set to an HDR one, there is no SDR look
to inherit, so the base image is graded through sRGB and the operator says so.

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
([.github/workflows/build.yml](.github/workflows/build.yml)) — it runs the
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

Renders a scene with a deliberately over-bright emitter, exports it through both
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
```

`ultrahdr_app` runs as a separate process rather than through ctypes on purpose:
a fault inside libultrahdr then cannot take Blender — and an unsaved render —
down with it.

## Licensing

Add-on source is GPL-3.0-or-later. The bundled binaries are built from
libultrahdr (Apache-2.0 / MIT) and libjpeg-turbo (IJG / BSD-3-Clause / zlib),
all GPL-compatible. The Linux binaries also contain parts of glibc (LGPL) and the
GCC runtime libraries. See [NOTICE](NOTICE) and [licenses/](licenses/).
