# SPDX-License-Identifier: GPL-3.0-or-later
"""The save dialog and the scripting export operator."""

import os
import shutil
import subprocess
import sys
import tempfile

import bpy
from bpy.props import StringProperty
from bpy.types import Operator
from bpy_extras.io_utils import ExportHelper

from . import encoder, pipeline, prefs, props

RENDER_RESULT = "Render Result"
DEFAULT_NAME = "render_ultrahdr"


def find_image(context, name=""):
    """Resolve the image to export.

    An explicit name wins; otherwise fall back to the Image Editor's active
    image, then to the render result.
    """
    if name:
        return bpy.data.images.get(name)

    space = getattr(context, "space_data", None)
    if space is not None and space.type == "IMAGE_EDITOR" and space.image is not None:
        return space.image

    return bpy.data.images.get(RENDER_RESULT)


def image_is_exportable(image):
    """Whether ``image`` has pixels we can save. Returns (ok, reason).

    This only drives the UI hint. The authoritative check is Blender's own
    error from save_render(), because a Render Result reports has_data=False
    and size=(0, 0) in background mode while still saving perfectly well.
    """
    if image is None:
        return False, "No image selected"
    if image.type == "RENDER_RESULT":
        if not image.has_data and not bpy.app.background:
            return False, "Render the scene first (F12)"
        return True, ""
    if image.size[0] == 0 or image.size[1] == 0:
        return False, "Image has no pixel data"
    return True, ""


def with_jpg_extension(path):
    """``path`` ending in .jpg, replacing any other image extension."""
    stem, ext = os.path.splitext(path)
    if ext.lower() in {".jpg", ".jpeg"}:
        return path
    if ext.lower() in bpy.path.extensions_image:
        return stem + ".jpg"
    return path + ".jpg"


def default_directory(context, image):
    """Where the save dialog opens the first time."""
    if image.type != "RENDER_RESULT" and image.filepath:
        return os.path.dirname(
            encoder.bpy_abspath(bpy.path.abspath(image.filepath, library=image.library))
        )
    path = context.scene.uhdr_settings.output_path
    if path.startswith("//") and not bpy.data.filepath:
        return os.path.expanduser("~")        # unsaved .blend: // means nothing yet
    return encoder.bpy_abspath(path)


def default_file_name(context, image):
    """The name the save dialog suggests, never that of the source image."""
    if image.type == "RENDER_RESULT":
        name = context.scene.uhdr_settings.file_name.strip() or DEFAULT_NAME
        return with_jpg_extension(name)
    source = bpy.path.basename(image.filepath) or image.name
    stem = os.path.splitext(source)[0]
    return bpy.path.clean_name(stem) + "_ultrahdr.jpg"


class _ExportBase:
    """What the save dialog and the scripting operator have in common."""

    def export(self, context, image, out_path):
        """Encode ``image`` to ``out_path``, reporting problems on the operator."""
        scene = context.scene
        settings = scene.uhdr_settings

        ok, reason = image_is_exportable(image)
        if not ok:
            self.report({"ERROR"}, reason)
            return {"CANCELLED"}

        try:
            binary = encoder.resolve_binary(prefs.binary_override(context))
        except encoder.EncoderNotFound as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        try:
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
        except OSError as exc:
            self.report({"ERROR"}, f"Cannot create output directory: {exc}")
            return {"CANCELLED"}

        work_dir = tempfile.mkdtemp(prefix="uhdr_")
        verbose = prefs.is_verbose(context)
        try:
            argv = self._prepare(
                scene, settings, image, binary, work_dir, out_path
            )
            if verbose:
                print("[UltraHDR]", " ".join(argv))
            output = encoder.run(argv)
            if verbose and output:
                print("[UltraHDR]", output)
        except (pipeline.PipelineError, encoder.EncoderError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        except MemoryError:
            self.report(
                {"ERROR"},
                f"Out of memory processing a {image.size[0]}x{image.size[1]} image",
            )
            return {"CANCELLED"}
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

        if not os.path.isfile(out_path):
            self.report({"ERROR"}, "ultrahdr_app reported success but wrote no file")
            return {"CANCELLED"}

        size_mb = os.path.getsize(out_path) / (1024 * 1024)
        self.report({"INFO"}, f"UltraHDR JPEG saved ({size_mb:.1f} MB): {out_path}")

        if settings.open_after_export:
            _open_externally(out_path)
        return {"FINISHED"}

    def _prepare(self, scene, settings, image, binary, work_dir, out_path):
        """Write the intent files and return the ultrahdr_app command line."""
        hdr_raw = os.path.join(work_dir, "hdr.raw")

        if settings.mode == "BLENDER":
            sdr_jpeg = os.path.join(work_dir, "sdr.jpg")
            device, fell_back = pipeline.write_sdr_jpeg(
                image, scene, sdr_jpeg, settings.sdr_quality
            )
            if fell_back:
                self.report(
                    {"WARNING"},
                    "Scene display is set to an HDR device; the SDR base image was "
                    "graded through sRGB instead.",
                )
            width, height = pipeline.write_hdr_raw_display(
                image, scene, hdr_raw, settings.resolved_hdr_view()
            )
            return encoder.build_encode_argv(
                binary,
                out_path,
                width,
                height,
                hdr_raw_path=hdr_raw,
                hdr_fmt=encoder.FMT_RGBA1010102,
                hdr_transfer=encoder.CT_HLG,
                hdr_gamut=encoder.CG_BT2100,
                hdr_range=encoder.CR_FULL,      # required for RGBA1010102
                sdr_jpeg_path=sdr_jpeg,
                sdr_gamut=pipeline.gamut_code_for(device),
                gainmap_quality=settings.gainmap_quality,
                gainmap_downsample=settings.gainmap_downsample,
                multi_channel_gainmap=settings.multi_channel_gainmap,
            )

        # AUTO: hand libultrahdr linear scene values and let it tone map.
        width, height = pipeline.write_hdr_raw_linear(
            image, scene, hdr_raw, settings.linear_sdr_white
        )
        return encoder.build_encode_argv(
            binary,
            out_path,
            width,
            height,
            hdr_raw_path=hdr_raw,
            hdr_fmt=encoder.FMT_RGBA_HALF_FLOAT,
            hdr_transfer=encoder.CT_LINEAR,     # required for half float
            hdr_gamut=encoder.CG_BT709,
            hdr_range=encoder.CR_FULL,
            sdr_jpeg_path=None,
            sdr_gamut=encoder.CG_BT709,
            sdr_quality=settings.sdr_quality,
            gainmap_quality=settings.gainmap_quality,
            gainmap_downsample=settings.gainmap_downsample,
            multi_channel_gainmap=settings.multi_channel_gainmap,
        )


class UHDR_OT_save_as(_ExportBase, Operator, ExportHelper):
    """Save this image as an Ultra HDR gain-map JPEG"""

    bl_idname = "uhdr.save_as"
    bl_label = "Save as UltraHDR"
    bl_options = {"REGISTER"}

    filename_ext = ".jpg"
    filter_glob: StringProperty(default="*.jpg;*.jpeg", options={"HIDDEN"})

    image_name: StringProperty(
        name="Image",
        description="Name of the image datablock to save. Empty means the "
                    "Image Editor's active image, or the render result",
        default="",
        options={"HIDDEN", "SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None

    def invoke(self, context, event):
        image = find_image(context, self.image_name)
        ok, reason = image_is_exportable(image)
        if not ok:
            self.report({"ERROR"}, reason)
            return {"CANCELLED"}

        # Once the dialog is open the active editor is the file browser, so the
        # Image Editor's image has to be pinned down now.
        self.image_name = image.name
        # Blender restores filepath from the previous save in this session.
        directory = os.path.dirname(self.filepath) or default_directory(context, image)
        self.filepath = os.path.join(directory, default_file_name(context, image))
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def check(self, _context):
        path = with_jpg_extension(self.filepath)
        if path == self.filepath or not os.path.basename(self.filepath):
            return False
        self.filepath = path
        return True

    def draw(self, context):
        props.draw_settings(self.layout, context.scene.uhdr_settings)

    def execute(self, context):
        if not os.path.basename(self.filepath):
            self.report({"ERROR"}, "No file name given")
            return {"CANCELLED"}
        out_path = with_jpg_extension(encoder.bpy_abspath(self.filepath))
        return self.export(context, find_image(context, self.image_name), out_path)


class UHDR_OT_export(_ExportBase, Operator):
    """Export to the directory and file name in the scene settings, for scripts"""

    bl_idname = "uhdr.export"
    bl_label = "Export UltraHDR JPEG"
    bl_options = {"REGISTER"}

    image_name: StringProperty(
        name="Image",
        description="Name of the image datablock to export. Empty means the "
                    "Image Editor's active image, or the render result",
        default="",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None

    def execute(self, context):
        settings = context.scene.uhdr_settings
        name = (settings.file_name or DEFAULT_NAME).strip()
        if name.lower().endswith((".jpg", ".jpeg")):
            name = os.path.splitext(name)[0]
        out_path = os.path.join(
            encoder.bpy_abspath(settings.output_path), name + ".jpg"
        )
        return self.export(context, find_image(context, self.image_name), out_path)


def _open_externally(path):
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
        elif sys.platform == "win32":
            os.startfile(path)  # noqa: S606 - Windows-only API
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError:
        pass


classes = (UHDR_OT_save_as, UHDR_OT_export)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
