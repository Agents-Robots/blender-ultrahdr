# Installation & Usage

Requires **Blender 5.0 or newer**. The HDR display transforms this add-on
depends on (`Rec.2100-HLG`, `AgX - HDR 1000 nits`) do not exist in Blender 4.x.

## Install

1. Download `ultrahdr_jpeg_export-<version>.zip` from the
   [latest release](https://github.com/Agents-Robots/blender-ultrahdr/releases/latest).
   The same file works on macOS (Apple Silicon and Intel), Windows (x64) and
   Linux (x64 and arm64). Do not unpack it.
2. In Blender: **Edit ▸ Preferences ▸ Add-ons**, click the **⌄** dropdown at the
   top right, choose **Install from Disk…**, and pick the zip.
3. Enable **UltraHDR JPEG Export** if it is not enabled already.
4. Expand its preferences and click **Check Encoder**. It should report the path
   of the bundled `ultrahdr_app`. If it does not, see Troubleshooting below.

This is an extension, not a legacy add-on — install the **zip**, not a loose
`.py` file.

## Export a render

1. Render the scene (**F12**).
2. In the render window, choose **Image ▸ Save as UltraHDR…**. The same button is
   in **Render Properties ▸ UltraHDR**.
3. Pick a folder and file name. In the sidebar, pick an **HDR View**
   (`AgX - HDR 1000 nits` matches Blender's default look), and adjust quality if
   you want.
4. Click **Save as UltraHDR**.

## Export any image

Open an image in the **Image Editor** and choose **Image ▸ Save as UltraHDR…**.
This works on loaded `.exr` files, so you can convert existing renders without
re-rendering.

## Settings

The save dialog's sidebar and **Render Properties ▸ UltraHDR** show the same
settings. They are stored with the scene.

- **Mode** — *Blender Graded* uses Blender's own SDR and HDR views. *Auto (Linear)*
  lets libultrahdr derive the SDR picture, which will not match your viewport.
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

## Scripting

```python
import bpy

bpy.context.scene.uhdr_settings.sdr_quality = 92

# Save a render, or any image in the file, to a path.
bpy.ops.render.render()
bpy.ops.uhdr.save_as(filepath="/tmp/shot.jpg", image_name="Render Result")
```

`bpy.ops.uhdr.export()` writes to the scene's `uhdr_settings.output_path` and
`file_name` instead. Both overwrite without asking, and both work in background
mode (`blender --background`).

UltraHDR is not in the format list of Blender's own *Save As* because that list is
fixed and add-ons cannot extend it.

## Seeing the result

You need an HDR screen with HDR switched on, and a viewer that supports gain maps,
such as Chrome on Windows or Google Photos on Android. Everywhere else the file
looks like a normal JPEG. Chrome on Android may show only the normal version, even
on an HDR screen: open the file in Google Photos to check it. Image editors
and websites that re-save the picture usually drop the gain map.

## Troubleshooting

**macOS cannot open the exported file** — files exported from Blender 5.3 with
version 1.0.3 are affected. Export them again with 1.1.0 or later.

**"The bundled ultrahdr_app binary is missing"** — the package was built without
a binary for your platform. Build one with `python3 tools/build_binaries.py`,
or point *ultrahdr_app Path* in the add-on preferences at an existing install.

**macOS refuses to run the binary** — if you unpacked the zip with Finder rather
than letting Blender install it, Gatekeeper will have quarantined the contents.
The add-on tries to clear this itself; if it cannot, run:

```sh
xattr -dr com.apple.quarantine ~/Library/Application\ Support/Blender/5.3/extensions/
```

**"View transform '…' is not available"** — you are on a custom OCIO
configuration. Blender's error lists every valid view name; pick one via
**HDR View ▸ Custom…**.

**"Render the scene first (F12)"** — the render result has no data yet. Note
that a render slot cleared with **X** also counts as empty.

**The HDR looks flat, or the SDR does not match my viewport** — check you are in
**Blender Graded** mode. *Auto (Linear)* deliberately hands the image to
libultrahdr's own tone mapper instead, and will not match what Blender shows.
