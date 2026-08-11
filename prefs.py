# SPDX-License-Identifier: GPL-3.0-or-later
"""Add-on preferences: binary override and diagnostics."""

import os

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy.types import AddonPreferences, Operator

from . import encoder


def get(context):
    """The preferences for this add-on, or None if it is not registered yet."""
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def binary_override(context):
    prefs = get(context)
    return prefs.binary_override if prefs else ""


def is_verbose(context):
    prefs = get(context)
    return bool(prefs and prefs.verbose)


class UHDR_OT_check_binary(Operator):
    """Verify that the ultrahdr_app binary can be located and executed"""

    bl_idname = "uhdr.check_binary"
    bl_label = "Check Encoder"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        prefs = get(context)
        try:
            binary = encoder.resolve_binary(binary_override(context))
        except encoder.EncoderNotFound as exc:
            _store_status(prefs, False, str(exc))
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        ok, message = encoder.self_test(binary)
        _store_status(prefs, ok, f"{binary}\n{message}" if not ok else binary)
        if ok:
            self.report({"INFO"}, f"Encoder OK: {binary}")
            return {"FINISHED"}
        self.report({"ERROR"}, f"Encoder failed: {message}")
        return {"CANCELLED"}


def _store_status(prefs, ok, message):
    if prefs is None:
        return
    prefs.status_ok = ok
    prefs.status_message = message


class UHDRPreferences(AddonPreferences):
    bl_idname = __package__

    binary_override: StringProperty(
        name="ultrahdr_app Path",
        description="Use this ultrahdr_app executable instead of the bundled one. "
                    "Leave empty to use the bundled binary",
        subtype="FILE_PATH",
        default="",
    )
    verbose: BoolProperty(
        name="Verbose Logging",
        description="Print the full ultrahdr_app command line and output to the console",
        default=False,
    )

    # Filled in by UHDR_OT_check_binary.
    status_ok: BoolProperty(default=False, options={"SKIP_SAVE"})
    status_message: StringProperty(default="", options={"SKIP_SAVE"})

    def draw(self, context):
        layout = self.layout

        col = layout.column()
        col.prop(self, "binary_override")
        col.prop(self, "verbose")

        box = layout.box()
        row = box.row()
        row.operator(UHDR_OT_check_binary.bl_idname, icon="CHECKMARK")

        bundled = encoder.bundled_binary_path()
        if bundled is None:
            box.label(
                text="No binary is bundled for this platform "
                     "(build one with tools/build_binaries.py)",
                icon="ERROR",
            )
        else:
            icon = "CHECKMARK" if os.path.isfile(bundled) else "ERROR"
            box.label(text=f"Bundled: {bundled}", icon=icon)

        if self.status_message:
            sub = box.column(align=True)
            sub.alert = not self.status_ok
            for line in self.status_message.splitlines():
                sub.label(text=line)


classes = (UHDR_OT_check_binary, UHDRPreferences)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
