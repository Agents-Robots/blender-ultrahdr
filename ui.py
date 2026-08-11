# SPDX-License-Identifier: GPL-3.0-or-later
"""Panels in Render Properties and the Image Editor sidebar."""

import bpy
from bpy.types import Panel

from .ops import UHDR_OT_export, find_image, image_is_exportable


def draw_export_ui(layout, context, image, image_name=""):
    settings = context.scene.uhdr_settings

    layout.use_property_split = True
    layout.use_property_decorate = False

    layout.prop(settings, "mode")

    col = layout.column(align=True)
    col.prop(settings, "output_path")
    col.prop(settings, "file_name")

    if settings.mode == "BLENDER":
        col = layout.column(align=True)
        col.prop(settings, "hdr_view")
        if settings.hdr_view == "CUSTOM":
            col.prop(settings, "hdr_view_custom", text="Name")
    else:
        layout.prop(settings, "linear_sdr_white")

    col = layout.column(align=True)
    col.prop(settings, "sdr_quality")
    col.prop(settings, "gainmap_quality")
    col.prop(settings, "gainmap_downsample")
    col.prop(settings, "multi_channel_gainmap")

    layout.prop(settings, "open_after_export")

    layout.separator()

    ok, reason = image_is_exportable(image)
    if not ok:
        layout.label(text=reason, icon="INFO")
    else:
        layout.label(text=f"{image.name}  —  {image.size[0]} x {image.size[1]}")

    row = layout.row()
    row.enabled = ok
    row.scale_y = 1.3
    op = row.operator(UHDR_OT_export.bl_idname, icon="IMAGE_DATA")
    op.image_name = image_name


class RENDER_PT_uhdr_export(Panel):
    bl_label = "Export UltraHDR"
    bl_idname = "RENDER_PT_uhdr_export"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        image = bpy.data.images.get("Render Result")
        # Pin the operator to the render result so it is unambiguous from here.
        draw_export_ui(self.layout, context, image, image_name="Render Result")


class IMAGE_PT_uhdr_export(Panel):
    bl_label = "Export UltraHDR"
    bl_idname = "IMAGE_PT_uhdr_export"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "Image"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return context.space_data.image is not None

    def draw(self, context):
        image = find_image(context)
        name = image.name if image is not None else ""
        draw_export_ui(self.layout, context, image, image_name=name)


classes = (RENDER_PT_uhdr_export, IMAGE_PT_uhdr_export)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
