# UltraHDR JPEG Export for Blender

Save renders and images from Blender as Ultra HDR JPEGs: ordinary `.jpg` files that
look normal everywhere and light up on HDR screens.

[![Paper lanterns over a lake at dusk, rendered in Blender](site/img/lanterns.jpg)](https://agents-robots.github.io/blender-ultrahdr/)

**[Project page with HDR examples](https://agents-robots.github.io/blender-ultrahdr/)** ·
**[Download](https://github.com/Agents-Robots/blender-ultrahdr/releases/latest)** ·
[Guide](docs/guide.md)

Blender 5 can show HDR, but it cannot write a JPEG with a gain map, the kind that
also works on screens and in programs without HDR. This extension adds that.

- **One file for every screen.** Without HDR, viewers show exactly the JPEG Blender
  would save. With HDR, highlights go brighter than white.
- **Your look, not a converter's.** Blender grades both the SDR and the HDR picture,
  with AgX, ACES or your own OCIO configuration.
- **Nothing else to install.** The encoder is included for macOS, Windows and Linux.

## Install

Requires Blender 5.0 or newer.

1. Download `ultrahdr_jpeg_export-<version>.zip` from the
   [latest release](https://github.com/Agents-Robots/blender-ultrahdr/releases/latest).
   One file covers macOS, Windows and Linux. Do not unpack it.
2. In Blender, open **Edit ▸ Preferences ▸ Add-ons ▸ ⌄ ▸ Install from Disk…** and
   pick the zip.

## Use

1. Render with **F12**, or open any image, such as an `.exr`, in the Image Editor.
2. Choose **Image ▸ Save as UltraHDR…**, pick a folder and name, and save.

The [guide](docs/guide.md) covers the settings, scripting and troubleshooting.

## Compatibility

Files carry the gain map metadata as ISO 21496-1 and as XMP (Android Ultra HDR v1).

| Checked with | Result |
|---|---|
| Chrome on Windows 11, HDR screen | Shows HDR |
| macOS 27 system decoder | Reads the image and its gain map as HDR |
| Viewers without gain map support | Show the normal JPEG |
| Google Photos on Android 17, HDR tablet | Shows HDR |
| Chrome 159 on the same tablet | Shows the normal JPEG, also for Ultra HDR photos from other sources |
| Android 14 and earlier | Should work through the XMP form, not tested |

## Documentation

- [Guide](docs/guide.md): installing, exporting, settings, scripting, troubleshooting
- [How it works](docs/how-it-works.md): grading, gain maps and file format choices
- [Development](docs/development.md): building, testing, packaging and releasing

## License

The add-on is [GPL-3.0-or-later](LICENSE). The bundled encoder is built from
[libultrahdr](https://github.com/google/libultrahdr) (Apache-2.0 / MIT) and
libjpeg-turbo (IJG / BSD-3-Clause / zlib). The Linux binaries also contain parts of
glibc (LGPL) and the GCC runtime libraries. See [NOTICE](NOTICE) and
[licenses/](licenses/).

This product includes Gain Map technology under license by Adobe.
