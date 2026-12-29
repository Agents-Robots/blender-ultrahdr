# SPDX-License-Identifier: GPL-3.0-or-later
"""Getting correctly graded pixels out of Blender and into libultrahdr's inputs.

Two things here are easy to get wrong and are the reason this module exists:

* ``bpy.data.images['Render Result'].pixels`` is always empty -- the datablock
  has no ImageUser, so pixel access returns nothing no matter what ``has_data``
  says. ``Image.save_render()`` is the only route to those pixels, so every
  intent goes out to a temporary file and comes back in.
* Blender's pixel buffer is bottom-up while libultrahdr expects a top-down
  raster, so the HDR plane must be flipped.
"""

import os
import re
from contextlib import contextmanager

import bpy
import numpy as np

from . import encoder
from .props import DISPLAY_TO_GAMUT, HDR_DISPLAY, HDR_DISPLAY_DEVICES

# Attributes snapshotted and restored around a save. Nested colour management
# structs are handled separately because their enums are order-dependent.
_FORMAT_ATTRS = (
    "media_type",
    "file_format",
    "color_mode",
    "color_depth",
    "quality",
    "compression",
    "exr_codec",
    "color_management",
)
_VIEW_ATTRS = ("view_transform", "look", "exposure", "gamma", "use_curve_mapping")


class PipelineError(Exception):
    """A Blender-side step of the export failed."""


# Views to fall back to when the requested one does not exist on the display we
# ended up with. Ordered most- to least- like Blender's default look.
_SDR_VIEW_FALLBACKS = ("AgX", "Filmic", "Standard")

# 'AgX - HDR 1000 nits' -> 'AgX', 'ACES 2.0 - HDR 4000 nits' -> 'ACES 2.0'.
_HDR_VIEW_SUFFIX = re.compile(r"\s*-\s*(?:HDR\s+\d+\s*nits|SDR)\s*$")


def sdr_counterpart_view(view_name):
    """The SDR view matching an HDR one, so a fallback keeps the user's look."""
    return _HDR_VIEW_SUFFIX.sub("", view_name or "").strip()


def set_view_transform(view_settings, *candidates):
    """Assign the first candidate the current display actually supports.

    This exists because rejecting a view transform leaves Blender in a state
    that *crashes* rather than erroring: assigning a view the display does not
    have raises TypeError but blanks ``view_transform`` to '', and an empty view
    makes create_ocio_display_processor() return null, which save_render()
    dereferences. So every assignment is verified by reading the value back, and
    a failure to land on anything valid is raised rather than swallowed.

    Returns the name that stuck.
    """
    tried = []
    for name in candidates:
        if not name or name in tried:
            continue
        tried.append(name)
        try:
            view_settings.view_transform = name
        except TypeError:
            continue
        if view_settings.view_transform == name:
            return name

    raise PipelineError(
        "Could not select a usable view transform (tried: "
        + ", ".join(repr(t) for t in tried)
        + "). Set Color Management to a standard view and try again."
    )


def set_look(view_settings, look):
    """Apply a look, falling back to none. Looks are tied to the view transform."""
    for candidate in (look, "None"):
        if not candidate:
            continue
        try:
            view_settings.look = candidate
        except TypeError:
            continue
        if view_settings.look == candidate:
            return


def _save_render(image, path, scene, **kwargs):
    """save_render() with Blender's own diagnostics turned into a PipelineError.

    Blender is the authority on whether an image has renderable data -- notably
    'Image "Render Result" does not have any image data' when nothing has been
    rendered yet -- so its message is worth passing straight through.
    """
    settings = scene.render.image_settings
    if settings.color_management == "OVERRIDE" and not settings.view_settings.view_transform:
        # Last line of defence: Blender segfaults on an empty view transform
        # instead of reporting an error, so never let one reach save_render().
        raise PipelineError(
            "Refusing to save with an empty view transform for display "
            f"'{settings.display_settings.display_device}' -- this would crash Blender."
        )
    try:
        image.save_render(path, scene=scene, **kwargs)
    except RuntimeError as exc:
        raise PipelineError(str(exc)) from exc


def _snapshot(owner, attrs):
    return {name: getattr(owner, name) for name in attrs if hasattr(owner, name)}


def _apply(owner, values):
    for name, value in values.items():
        try:
            setattr(owner, name, value)
        except (AttributeError, TypeError):
            # A view transform can become invalid for the display we just
            # restored; the next assignment in the sequence fixes it up.
            pass


@contextmanager
def temp_image_settings(scene):
    """Restore ``scene.render.image_settings`` afterwards, exception or not.

    Yields the live settings for the caller to modify.
    """
    settings = scene.render.image_settings
    fmt = _snapshot(settings, _FORMAT_ATTRS)
    display = settings.display_settings.display_device
    view = _snapshot(settings.view_settings, _VIEW_ATTRS)
    linear_cs = settings.linear_colorspace_settings.name
    try:
        yield settings
    finally:
        # Display first: the set of valid view transforms depends on it.
        try:
            settings.display_settings.display_device = display
        except TypeError:
            pass
        _apply(settings.view_settings, view)
        # Restoring the display can blank the view transform, and leaving an
        # empty one behind would crash the *next* save Blender attempts -- ours
        # or the user's. Repair it before handing control back.
        if not settings.view_settings.view_transform:
            try:
                set_view_transform(
                    settings.view_settings,
                    view.get("view_transform", ""),
                    sdr_counterpart_view(view.get("view_transform", "")),
                    *_SDR_VIEW_FALLBACKS,
                )
            except PipelineError:
                pass
        _apply(settings, fmt)
        try:
            settings.linear_colorspace_settings.name = linear_cs
        except TypeError:
            pass


def apply_hdr_view(settings, view_name):
    """Point ``settings`` at the HDR display and the requested view transform.

    Blender's colour-management enums cannot be enumerated from Python, so the
    only way to validate a view name is to assign it. The TypeError Blender
    raises lists every valid option, which makes for a genuinely useful message.
    """
    try:
        settings.display_settings.display_device = HDR_DISPLAY
    except TypeError as exc:
        raise PipelineError(
            f"This Blender build has no '{HDR_DISPLAY}' display device. "
            f"UltraHDR export needs Blender 5.0 or newer with the bundled OCIO "
            f"configuration.\n{exc}"
        ) from exc

    if not view_name:
        raise PipelineError("No HDR view transform selected.")

    # No silent fallback here: the user picked a specific HDR view, and
    # substituting a different one would quietly change the output.
    try:
        settings.view_settings.view_transform = view_name
    except TypeError as exc:
        raise PipelineError(
            f"View transform '{view_name}' is not available on the "
            f"{HDR_DISPLAY} display.\n{exc}"
        ) from exc
    if settings.view_settings.view_transform != view_name:
        raise PipelineError(
            f"Blender did not accept view transform '{view_name}' on the "
            f"{HDR_DISPLAY} display."
        )


def sdr_display_for(scene):
    """Choose the display device for the SDR base image.

    Normally this is whatever the user is looking at, so the JPEG a legacy
    viewer shows is exactly Blender's usual output. If the scene itself is set
    to an HDR display there is no SDR look to inherit, so fall back to sRGB.
    """
    device = scene.display_settings.display_device
    if device in HDR_DISPLAY_DEVICES:
        return "sRGB", True
    return device, False


def gamut_code_for(display_device):
    return DISPLAY_TO_GAMUT.get(display_device, encoder.CG_BT709)


def write_sdr_jpeg(image, scene, path, quality):
    """Save the SDR base image through Blender's normal view transform.

    Returns (display_device_used, fell_back) so the caller can warn.
    """
    device, fell_back = sdr_display_for(scene)

    with temp_image_settings(scene) as settings:
        if hasattr(settings, "media_type"):
            settings.media_type = "IMAGE"
        settings.file_format = "JPEG"
        settings.color_mode = "RGB"
        settings.quality = quality
        if fell_back:
            # Scene is on an HDR display: override to sRGB but keep the look.
            settings.color_management = "OVERRIDE"
            settings.display_settings.display_device = device
            _copy_view_settings(scene.view_settings, settings.view_settings)
        else:
            settings.color_management = "FOLLOW_SCENE"
        _save_render(image, path, scene, quality=quality)

    if not os.path.isfile(path):
        raise PipelineError(f"Blender did not write the SDR base image: {path}")
    _repair_icc_numbering(path)
    return device, fell_back


def _repair_icc_numbering(path):
    """Number the ICC profile segments of a JPEG from 1, as the ICC spec requires.

    Blender 5.3.0 labels its profile "part 0 of 1". libultrahdr copies the
    segment as it is, and macOS ImageIO then refuses the whole file.
    """
    with open(path, "rb") as handle:
        data = bytearray(handle.read())

    signature = b"ICC_PROFILE\0"
    numbers = []                              # offsets of the sequence numbers
    pos = 2
    while pos + 4 <= len(data) and data[pos] == 0xFF and data[pos + 1] != 0xDA:
        if data[pos + 1] == 0xE2 and data.startswith(signature, pos + 4):
            numbers.append(pos + 4 + len(signature))
        pos += 2 + int.from_bytes(data[pos + 2:pos + 4], "big")

    if not any(data[offset] == 0 for offset in numbers):
        return
    for offset in numbers:
        data[offset] += 1
    with open(path, "wb") as handle:
        handle.write(data)


def _copy_view_settings(src, dst):
    """Carry the scene's grading onto an override that uses a different display.

    The source view is often an HDR one ('AgX - HDR 1000 nits') that the SDR
    display does not have, so try its SDR counterpart ('AgX') before the generic
    fallbacks. Returns the view transform that was applied.
    """
    for name in ("exposure", "gamma"):
        if hasattr(src, name) and hasattr(dst, name):
            setattr(dst, name, getattr(src, name))

    wanted = src.view_transform
    applied = set_view_transform(
        dst, wanted, sdr_counterpart_view(wanted), *_SDR_VIEW_FALLBACKS
    )
    set_look(dst, src.look)
    return applied


def write_hdr_raw_display(image, scene, path, view_name):
    """Grade through the HDR display and write a packed RGBA1010102 plane.

    Returns (width, height).

    A 16-bit PNG is the transport: Blender applies the display transform on
    save, and reloading it as 'Non-Color' hands back the encoded code values
    untouched. libultrahdr wants 10-bit, which the PNG's 16 bits carry
    losslessly.
    """
    png_path = path + ".hdr.png"
    try:
        with temp_image_settings(scene) as settings:
            if hasattr(settings, "media_type"):
                settings.media_type = "IMAGE"
            settings.file_format = "PNG"
            settings.color_mode = "RGB"
            settings.color_depth = "16"
            settings.compression = 0          # Speed over size; the file is temporary.
            settings.color_management = "OVERRIDE"
            apply_hdr_view(settings, view_name)
            # Keep grading consistent with the SDR intent.
            settings.view_settings.exposure = scene.view_settings.exposure
            settings.view_settings.gamma = scene.view_settings.gamma
            _save_render(image, png_path, scene)

        if not os.path.isfile(png_path):
            raise PipelineError(f"Blender did not write the HDR intent: {png_path}")

        width, height, rgb = _read_non_color_rgb(png_path)
        _pack_rgba1010102(rgb, path)
        return width, height
    finally:
        _unlink(png_path)


def write_hdr_raw_linear(image, scene, path, sdr_white):
    """Write a linear half-float plane for libultrahdr's own tone mapper.

    libultrahdr reads UHDR_CT_LINEAR as SDR-white-relative: 1.0 is 203 nits and
    values are clipped at 10000/203. ``sdr_white`` is the linear scene value
    that should land on 1.0.

    Returns (width, height).
    """
    exr_path = path + ".linear.exr"
    try:
        with temp_image_settings(scene) as settings:
            if hasattr(settings, "media_type"):
                settings.media_type = "IMAGE"
            settings.file_format = "OPEN_EXR"
            settings.color_mode = "RGB"
            settings.color_depth = "32"
            settings.exr_codec = "NONE"
            # EXR ignores the view transform and writes scene-linear, so pin the
            # primaries to match the -C bt709 we tell libultrahdr.
            settings.linear_colorspace_settings.name = "Linear Rec.709"
            _save_render(image, exr_path, scene)

        if not os.path.isfile(exr_path):
            raise PipelineError(f"Blender did not write the HDR intent: {exr_path}")

        width, height, rgb = _read_non_color_rgb(exr_path)
        rgb = rgb / max(sdr_white, 1e-6)
        # kMaxPixelFloatHdrLinear in libultrahdr: 10000 nits / 203 nits.
        np.clip(rgb, 0.0, 10000.0 / 203.0, out=rgb)

        plane = np.ones((height, width, 4), dtype=np.float16)
        plane[..., :3] = rgb.astype(np.float16)
        plane.tofile(path)
        return width, height
    finally:
        _unlink(exr_path)


def _read_non_color_rgb(path):
    """Load an image file and return (width, height, top-down float32 RGB).

    'Non-Color' is essential: without it Blender would apply the file's
    colour space on load and undo the display transform we just baked in.
    """
    tmp = bpy.data.images.load(path)
    try:
        tmp.colorspace_settings.name = "Non-Color"
        width, height = tmp.size[0], tmp.size[1]
        if width == 0 or height == 0:
            raise PipelineError(f"Reloaded intent has no pixels: {path}")
        buf = np.empty(width * height * 4, dtype=np.float32)
        tmp.pixels.foreach_get(buf)
    finally:
        bpy.data.images.remove(tmp)

    # Blender's buffer starts at the bottom row; libultrahdr wants top-down.
    rgb = np.flipud(buf.reshape(height, width, 4)[..., :3])
    return width, height, np.ascontiguousarray(rgb)


def _pack_rgba1010102(rgb, path):
    """Quantise to 10 bits and pack as little-endian RGBA1010102.

    Layout per libultrahdr's getRgba1010102Pixel(): R in bits 0-9, G in 10-19,
    B in 20-29, A in 30-31. Alpha is forced opaque -- UltraHDR JPEG has none.
    """
    q = np.rint(np.clip(rgb, 0.0, 1.0) * 1023.0).astype(np.uint32)
    packed = (
        q[..., 0]
        | (q[..., 1] << np.uint32(10))
        | (q[..., 2] << np.uint32(20))
        | np.uint32(3) << np.uint32(30)
    )
    packed.astype("<u4").tofile(path)


def _unlink(path):
    try:
        os.remove(path)
    except OSError:
        pass
