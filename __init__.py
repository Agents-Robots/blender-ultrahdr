# SPDX-License-Identifier: GPL-3.0-or-later
"""UltraHDR JPEG Export — a Blender extension.

Exports renders and images as Ultra HDR gain-map JPEGs using a bundled
libultrahdr ``ultrahdr_app`` binary. Metadata lives in blender_manifest.toml;
this add-on targets Blender 5.0+ only, so there is deliberately no bl_info.
"""

from . import ops, prefs, props, ui

_MODULES = (props, prefs, ops, ui)


def register():
    for module in _MODULES:
        module.register()


def unregister():
    for module in reversed(_MODULES):
        module.unregister()
