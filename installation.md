# Installation & Usage

Requires **Blender 5.0 or newer**. The HDR display transforms this add-on
depends on (`Rec.2100-HLG`, `AgX - HDR 1000 nits`) do not exist in Blender 4.x.

## Install

1. Get `ultrahdr_jpeg_export-<version>.zip` from the releases page, or build it
   yourself with `python3 tools/make_extension_zip.py`.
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

## Troubleshooting

**"The bundled ultrahdr_app binary is missing"** — the package was built without
a binary for your platform. Build one with `python3 tools/build_binaries.py`,
or point *ultrahdr_app Path* in the add-on preferences at an existing install.

**macOS refuses to run the binary** — if you unpacked the zip with Finder rather
than letting Blender install it, Gatekeeper will have quarantined the contents.
The add-on tries to clear this itself; if it cannot, run:

```sh
xattr -dr com.apple.quarantine ~/Library/Application\ Support/Blender/5.2/extensions/
```

**"View transform '…' is not available"** — you are on a custom OCIO
configuration. Blender's error lists every valid view name; pick one via
**HDR View ▸ Custom…**.

**"Render the scene first (F12)"** — the render result has no data yet. Note
that a render slot cleared with **X** also counts as empty.

**The HDR looks flat, or the SDR does not match my viewport** — check you are in
**Blender Graded** mode. *Auto (Linear)* deliberately hands the image to
libultrahdr's own tone mapper instead, and will not match what Blender shows.
