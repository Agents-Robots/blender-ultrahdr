# SPDX-License-Identifier: GPL-3.0-or-later
"""The Image menu entry and the Render Properties panel."""

import bpy
from bpy.types import Panel

from . import props
from .ops import RENDER_RESULT, UHDR_OT_save_as, find_image, image_is_exportable


def draw_save_as(layout, image, icon="NONE"):
    """A button or menu entry that opens the save dialog for ``image``."""
    ok, _reason = image_is_exportable(image)
    row = layout.row()
    row.enabled = ok
    row.operator_context = "INVOKE_DEFAULT"
    op = row.operator(UHDR_OT_save_as.bl_idname, text="Save as UltraHDR...", icon=icon)
    op.image_name = image.name if image is not None else ""


def draw_image_menu(self, context):
    if context.space_data.image is None:
        return
    self.layout.separator()
    draw_save_as(self.layout, find_image(context))


class RENDER_PT_uhdr_export(Panel):
    bl_label = "UltraHDR"
    bl_idname = "RENDER_PT_uhdr_export"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "render"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        props.draw_settings(layout, context.scene.uhdr_settings)
        layout.separator()

        image = bpy.data.images.get(RENDER_RESULT)
        ok, reason = image_is_exportable(image)
        if not ok:
            if image is None:
                reason = "Render the scene first (F12)"
            layout.label(text=reason, icon="INFO")
        draw_save_as(layout, image, icon="FILE_TICK")


classes = (RENDER_PT_uhdr_export,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.IMAGE_MT_image.append(draw_image_menu)


def unregister():
    bpy.types.IMAGE_MT_image.remove(draw_image_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
