# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene-level settings for the UltraHDR JPEG exporter."""

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

# Views that Blender 5.x's bundled OCIO config exposes on the Rec.2100-HLG
# display. Blender's colour-management enums are dynamic and cannot be listed
# through the Python RNA API (they introspect as a single 'NONE' item), so this
# list is static. Anything outside it is reachable through 'CUSTOM', and
# pipeline.apply_hdr_view() validates the final choice against Blender itself.
#
# HLG offers only the 1000 nit variants: it is a relative system normalised to
# a 1000 nit reference display, so there is no 2000/4000 nit counterpart.
HDR_VIEW_ITEMS = [
    ("AgX - HDR 1000 nits", "AgX - HDR 1000 nits",
     "Blender's default AgX look, tone mapped for a 1000 nit HDR display"),
    ("ACES 2.0 - HDR 1000 nits", "ACES 2.0 - HDR 1000 nits", "ACES 2.0 at 1000 nits"),
    ("ACES 1.3 - HDR 1000 nits", "ACES 1.3 - HDR 1000 nits", "ACES 1.3 at 1000 nits"),
    ("Standard", "Standard",
     "No tone mapping. Scene values are encoded directly and will clip hard"),
    ("CUSTOM", "Custom...",
     "Type a view transform name, for use with a custom OCIO configuration"),
]

# The HDR display device the exporter grades through.
#
# HLG rather than PQ, for two reasons. Blender's HDR views are HLG-native --
# 'AgX - HDR 1000 nits' resolves to the view transform 'AgX Rec.2100-HLG - HDR
# 1000 nits (P3 D65)' -- so going via PQ added a needless conversion. And when
# the HDR intent is PQ, libultrahdr tags the *gain map* with a 30 KB PQ monitor
# ICC profile (PQ's curve has to be stored as a sampled LUT), which macOS
# ImageIO rejects outright: Finder, Preview and Quick Look then refuse to open
# the file at all. The bundled encoder attaches no profile to the gain map, but an
# ISO 21496-1-only ultrahdr_app set in the preferences does; its HLG profile is a
# 944-byte parametric curve and opens fine everywhere.
HDR_DISPLAY = "Rec.2100-HLG"

# Displays that are *not* usable as the SDR base image.
HDR_DISPLAY_DEVICES = {"Rec.2100-PQ", "Rec.2100-HLG"}

# Display device -> libultrahdr colour gamut code for -c / -C.
#   0 = bt709, 1 = display_p3, 2 = bt2100
DISPLAY_TO_GAMUT = {
    "sRGB": 0,
    "Rec.1886": 0,
    "Display P3": 1,
    "Rec.2020": 2,
    "Rec.2100-PQ": 2,
    "Rec.2100-HLG": 2,
}


class UHDRExportSettings(PropertyGroup):
    mode: EnumProperty(
        name="Mode",
        description="How the SDR base image and HDR rendition are produced",
        items=[
            ("BLENDER", "Blender Graded",
             "Blender renders both intents: the SDR base through your normal view "
             "transform and the HDR rendition through the Rec.2100-HLG display. "
             "libultrahdr only computes the gain map between them. Recommended"),
            ("AUTO", "Auto (Linear)",
             "Hand libultrahdr the linear scene-referred image and let it derive the "
             "SDR base with its own tone mapper. The JPEG will not match your viewport"),
        ],
        default="BLENDER",
    )

    output_path: StringProperty(
        name="Output Directory",
        description="Directory uhdr.export writes to, and where the save dialog "
                    "first opens for a render",
        default="//",
        subtype="DIR_PATH",
    )
    file_name: StringProperty(
        name="File Name",
        description="File name uhdr.export writes, and the save dialog suggests for "
                    "a render, without the .jpg extension",
        default="render_ultrahdr",
    )

    sdr_quality: IntProperty(
        name="SDR Quality",
        description="JPEG quality of the base image that SDR viewers see",
        default=95, min=1, max=100,
    )
    gainmap_quality: IntProperty(
        name="Gain Map Quality",
        description="JPEG quality of the embedded gain map",
        default=95, min=1, max=100,
    )
    gainmap_downsample: IntProperty(
        name="Gain Map Downsample",
        description="Scale factor for the gain map. Higher values shrink the file at "
                    "the cost of highlight detail",
        default=1, min=1, max=128,
    )
    multi_channel_gainmap: BoolProperty(
        name="Multi-Channel Gain Map",
        description="Store a separate gain map per colour channel. Disable for a "
                    "smaller, single-channel gain map",
        default=True,
    )

    hdr_view: EnumProperty(
        name="HDR View",
        description="View transform used for the HDR rendition on the "
                    f"{HDR_DISPLAY} display",
        items=HDR_VIEW_ITEMS,
        default="AgX - HDR 1000 nits",
    )
    hdr_view_custom: StringProperty(
        name="Custom HDR View",
        description="Exact view transform name from your OCIO configuration",
        default="",
    )

    # AUTO mode only.
    linear_sdr_white: FloatProperty(
        name="SDR White",
        description="Linear scene value that maps to SDR white (203 nits). Lower "
                    "values brighten the image",
        default=1.0, min=0.001, soft_max=16.0,
    )

    open_after_export: BoolProperty(
        name="Open When Done",
        description="Open the finished file in the system image viewer",
        default=False,
    )

    def resolved_hdr_view(self):
        """The view transform name to actually hand to Blender."""
        if self.hdr_view == "CUSTOM":
            return self.hdr_view_custom.strip()
        return self.hdr_view


def draw_settings(layout, settings):
    """Draw the export settings. Shared by the save dialog and the panel."""
    layout.use_property_split = True
    layout.use_property_decorate = False

    layout.prop(settings, "mode")
    if settings.mode == "BLENDER":
        col = layout.column(align=True)
        col.prop(settings, "hdr_view")
        if settings.hdr_view == "CUSTOM":
            col.prop(settings, "hdr_view_custom", text="Name")
    else:
        layout.prop(settings, "linear_sdr_white")

    col = layout.column(align=True)
    col.prop(settings, "sdr_quality")

    # Short labels under a heading: the dialog's sidebar cuts long ones off.
    layout.label(text="Gain Map")
    col = layout.column(align=True)
    col.prop(settings, "gainmap_quality", text="Quality")
    col.prop(settings, "gainmap_downsample", text="Downsample")
    col.prop(settings, "multi_channel_gainmap", text="Multi-Channel")

    layout.prop(settings, "open_after_export")


classes = (UHDRExportSettings,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.uhdr_settings = bpy.props.PointerProperty(type=UHDRExportSettings)


def unregister():
    del bpy.types.Scene.uhdr_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
