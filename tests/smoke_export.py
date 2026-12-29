# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless end-to-end check. Run with:

    blender --background --factory-startup --python tests/smoke_export.py

Renders a tiny scene containing a deliberately over-bright emitter, exports it
through both modes, and verifies the results with the bundled binary. Exits
non-zero on any failure, so CI can gate on it.
"""

import os
import re
import sys
import tempfile
import traceback

import bpy
import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Deliberately not derived from the directory name: a checkout can live in a
# directory that is not a legal Python identifier (a repo called
# "blender-ultrahdr" clones into a hyphenated folder), and load_addon() imports
# the package by explicit path rather than by name for exactly that reason.
ADDON_MODULE = "ultrahdr_jpeg_export"
addon = None  # set by load_addon()

FAILURES = []


def check(condition, message):
    if condition:
        print(f"  ok   {message}")
    else:
        print(f"  FAIL {message}")
        FAILURES.append(message)
    return condition


def load_addon():
    """Import the source tree as a package, whatever the directory is called.

    Loading by explicit path keeps the test runnable straight from a checkout,
    without installing a built .zip first and without the clone directory having
    to be a valid Python identifier. ``submodule_search_locations`` is what makes
    it a *package*, so the add-on's own relative imports resolve; registering it
    in ``sys.modules`` before executing it is what lets those imports find it.
    """
    import importlib.util

    global addon
    init_py = os.path.join(REPO_ROOT, "__init__.py")
    spec = importlib.util.spec_from_file_location(
        ADDON_MODULE, init_py, submodule_search_locations=[REPO_ROOT]
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load the add-on from {init_py}")

    addon = importlib.util.module_from_spec(spec)
    sys.modules[ADDON_MODULE] = addon
    try:
        spec.loader.exec_module(addon)
    except BaseException:
        del sys.modules[ADDON_MODULE]
        raise

    addon.register()
    return addon


def build_scene(width=160, height=120):
    """A scene with a genuine highlight: an emitter far above diffuse white."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # Cycles on CPU, deliberately: the export pipeline does not care which engine
    # produced the pixels, and EEVEE needs a GPU context. On a headless machine
    # without libEGL -- a bare CI runner, a render server -- EEVEE aborts the
    # whole process with "Couldn't open libEGL.so.1", taking the test with it.
    scene.render.engine = "CYCLES"
    if hasattr(scene, "cycles"):
        scene.cycles.device = "CPU"
        scene.cycles.samples = 16
        scene.cycles.use_denoising = False

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False

    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0, 0, 0))
    sphere = bpy.context.object
    material = bpy.data.materials.new("Emitter")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 0.55, 0.2, 1.0)
    emission.inputs["Strength"].default_value = 60.0   # far into HDR territory
    output = nodes.new("ShaderNodeOutputMaterial")
    material.node_tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    sphere.data.materials.append(material)

    # A mid-grey backdrop so the SDR base is not just black around the highlight.
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, -2))
    backdrop = bpy.context.object
    backdrop_mat = bpy.data.materials.new("Backdrop")
    backdrop_mat.use_nodes = True
    backdrop.data.materials.append(backdrop_mat)

    bpy.ops.object.light_add(type="SUN", location=(4, -4, 6))
    bpy.context.object.data.energy = 3.0

    bpy.ops.object.camera_add(location=(0, -6, 1.5), rotation=(1.35, 0, 0))
    scene.camera = bpy.context.object
    return scene


def export(scene, mode, out_dir, name, **overrides):
    settings = scene.uhdr_settings
    settings.mode = mode
    settings.output_path = out_dir
    settings.file_name = name
    for key, value in overrides.items():
        setattr(settings, key, value)

    result = bpy.ops.uhdr.export(image_name="Render Result")
    path = os.path.join(out_dir, name + ".jpg")
    return result, path


def test_pixel_orientation(scene, out_dir):
    """A missed vertical flip is invisible in a symmetric scene, so force asymmetry."""
    pipeline = addon.pipeline

    image = bpy.data.images.new("Ramp", 32, 16, float_buffer=True)
    px = np.zeros((16, 32, 4), dtype=np.float32)
    px[..., 3] = 1.0
    px[12:, :, :3] = 4.0          # bright band near the TOP of the image
    image.pixels.foreach_set(px.ravel())

    raw_path = os.path.join(out_dir, "orient.raw")
    width, height = pipeline.write_hdr_raw_display(
        image, scene, raw_path, "AgX - HDR 1000 nits"
    )
    check((width, height) == (32, 16), f"HDR plane is {width}x{height}, expected 32x16")

    packed = np.fromfile(raw_path, dtype="<u4").reshape(height, width)
    top = (packed[0] & 0x3FF).mean()
    bottom = (packed[-1] & 0x3FF).mean()
    check(
        top > bottom,
        f"top row is brighter than the bottom row (top={top:.0f}, bottom={bottom:.0f}) "
        "- catches a missing vertical flip",
    )
    bpy.data.images.remove(image)


def test_channel_order(scene, out_dir):
    """A swapped R/B in the 1010102 packing would otherwise pass unnoticed."""
    pipeline = addon.pipeline

    image = bpy.data.images.new("Red", 8, 8, float_buffer=True)
    px = np.zeros((8, 8, 4), dtype=np.float32)
    px[..., 0] = 2.0              # pure red
    px[..., 3] = 1.0
    image.pixels.foreach_set(px.ravel())

    raw_path = os.path.join(out_dir, "red.raw")
    pipeline.write_hdr_raw_display(image, scene, raw_path, "Standard")
    packed = np.fromfile(raw_path, dtype="<u4")
    red = (packed & 0x3FF).mean()
    blue = ((packed >> 20) & 0x3FF).mean()
    check(
        red > blue,
        f"red channel dominates for a red input (R={red:.0f}, B={blue:.0f}) "
        "- catches swapped RGBA1010102 bit fields",
    )
    check(
        bool(np.all((packed >> 30) == 3)),
        "alpha bits are set opaque",
    )
    bpy.data.images.remove(image)


def test_hdr_scene_display(scene, out_dir):
    """Export while the scene itself is on an HDR display.

    Regression test. Assigning a view transform the display does not have
    raises TypeError but leaves view_transform EMPTY, and saving with an empty
    view crashed Blender outright inside create_ocio_display_processor(). The
    SDR base must fall back to a real view instead.
    """
    pipeline = addon.pipeline

    saved = (
        scene.display_settings.display_device,
        scene.view_settings.view_transform,
    )
    try:
        scene.display_settings.display_device = "Rec.2100-HLG"
        scene.view_settings.view_transform = "AgX - HDR 1000 nits"

        device, fell_back = pipeline.sdr_display_for(scene)
        check(fell_back and device == "sRGB", f"falls back to sRGB (got {device})")

        sdr_path = os.path.join(out_dir, "hdr_scene_sdr.jpg")
        pipeline.write_sdr_jpeg(
            bpy.data.images["Render Result"], scene, sdr_path, 90
        )
        check(os.path.isfile(sdr_path), "SDR base saved without crashing Blender")

        result, path = export(scene, "BLENDER", out_dir, "hdr_scene")
        check("FINISHED" in result, f"full export from an HDR scene: {result}")
        check(os.path.isfile(path), "output file exists")
    finally:
        scene.display_settings.display_device = saved[0]
        scene.view_settings.view_transform = saved[1]

    check(
        pipeline.sdr_counterpart_view("AgX - HDR 1000 nits") == "AgX",
        "HDR view names map to their SDR counterpart",
    )
    check(
        pipeline.sdr_counterpart_view("ACES 2.0 - HDR 4000 nits") == "ACES 2.0",
        "ACES HDR view names map to their SDR counterpart",
    )


def jpeg_segments(blob):
    """Yield (marker, length, payload) for each JPEG segment before the scan."""
    i = 2
    while i < len(blob) - 1 and blob[i] == 0xFF:
        marker = blob[i + 1]
        if marker == 0xDA:                    # SOS: entropy data to the end
            return
        length = int.from_bytes(blob[i + 2:i + 4], "big")
        yield marker, length, blob[i + 4:i + 2 + length]
        i += 2 + length


def split_images(path):
    """The primary and gain map JPEGs of an exported file, as bytes."""
    with open(path, "rb") as handle:
        data = handle.read()
    split = data.find(b"\xff\xd9") + 2
    return data[:split], data[split:]


def gainmap_icc_size(path):
    """Size of the ICC profile attached to the gain map image, or 0."""
    for marker, length, payload in jpeg_segments(split_images(path)[1]):
        if marker == 0xE2 and payload.startswith(b"ICC_PROFILE"):
            return length
    return 0


def xmp_packet(jpeg):
    """The XMP packet of a JPEG as text, or an empty string."""
    prefix = b"http://ns.adobe.com/xap/1.0/\0"
    for marker, _length, payload in jpeg_segments(jpeg):
        if marker == 0xE1 and payload.startswith(prefix):
            return payload[len(prefix):].decode("utf-8")
    return ""


def iso_gainmap_metadata(jpeg):
    """ISO 21496-1 metadata of a gain map JPEG, under the hdrgm: names.

    Returns None without a metadata block. Every value but the headrooms is a
    list with one entry per signalled channel (1 or 3).
    """
    prefix = b"urn:iso:std:iso:ts:21496:-1\0"
    for marker, _length, payload in jpeg_segments(jpeg):
        if marker == 0xE2 and payload.startswith(prefix):
            break
    else:
        return None

    body = payload[len(prefix):]
    flags = body[4]                           # after two uint16 versions
    pos = 5
    common = None

    def read(signed=False):
        nonlocal pos
        value = int.from_bytes(body[pos:pos + 4], "big", signed=signed)
        pos += 4
        return value

    def fraction(signed=False):
        numerator = read(signed)
        return numerator / (common if common is not None else read())

    if flags & 0x08:
        common = read()
    out = {"HDRCapacityMin": fraction(), "HDRCapacityMax": fraction()}
    fields = (("GainMapMin", True), ("GainMapMax", True), ("Gamma", False),
              ("OffsetSDR", True), ("OffsetHDR", True))
    for name, _signed in fields:
        out[name] = []
    for _channel in range(3 if flags & 0x80 else 1):
        for name, signed in fields:
            out[name].append(fraction(signed))
    out["base_color_space"] = bool(flags & 0x40)
    return out


def check_dual_metadata(path):
    """The gain map must be described in both XMP and ISO 21496-1, identically.

    XMP is all that readers older than ISO 21496-1 understand; without it they
    show the file as SDR. It cannot say that the gain map is in the HDR image's
    gamut, so the ISO block must declare the base gamut for the two to agree.
    """
    primary, gainmap = split_images(path)

    directory = xmp_packet(primary)
    check('hdrgm:Version="1.0"' in directory, "primary image XMP has hdrgm:Version")
    length = re.search(r'Item:Length="(\d+)"', directory)
    check(
        length is not None and int(length.group(1)) == len(gainmap),
        f"XMP directory gives the gain map's real length ({len(gainmap)} bytes)",
    )

    xmp = dict(re.findall(r'hdrgm:(\w+)="([^"]*)"', xmp_packet(gainmap)))
    iso = iso_gainmap_metadata(gainmap)
    if not check(bool(xmp), "gain map carries XMP metadata"):
        return
    if not check(iso is not None, "gain map carries ISO 21496-1 metadata"):
        return

    check(xmp.get("BaseRenditionIsHDR") == "False", "XMP marks the base image as SDR")
    check(iso.pop("base_color_space"), "ISO metadata puts the gain map in the base gamut")
    for name, expected in iso.items():
        values = expected if isinstance(expected, list) else [expected]
        got = float(xmp.get(name, "nan"))
        check(
            all(abs(got - value) < 1e-3 for value in values),
            f"{name} agrees between XMP ({got:g}) and ISO "
            f"({', '.join(f'{value:g}' for value in values)})",
        )


def check_gainmap_range(path):
    """The gain map's range must stay limited, or its 8-bit steps become coarse.

    The scene's emitter and black areas exceed the limits, so an unlimited encode
    fails this. The HDR headroom must still be Blender's 1000 nit peak.
    """
    iso = iso_gainmap_metadata(split_images(path)[1])
    if not check(iso is not None, "gain map carries ISO 21496-1 metadata"):
        return
    low, high = min(iso["GainMapMin"]), max(iso["GainMapMax"])
    check(
        low >= np.log2(addon.encoder.MIN_CONTENT_BOOST) - 1e-3
        and high <= np.log2(addon.encoder.MAX_CONTENT_BOOST) + 1e-3,
        f"gain map range is limited ({low:g} to {high:g} stops)",
    )
    check(
        abs(iso["HDRCapacityMax"] - np.log2(1000 / 203)) < 0.01,
        f"HDR headroom is {iso['HDRCapacityMax']:g} stops",
    )


def test_viewer_compatibility(scene, out_dir):
    """The exported file must be readable by strict decoders, not just Chrome.

    Regression test. Encoding the HDR intent as PQ makes libultrahdr tag the
    gain map with a ~30 KB PQ monitor ICC profile (PQ's curve has to be a
    sampled LUT). macOS ImageIO rejects the whole file over it, so Finder,
    Preview and Quick Look cannot open the image at all -- while Chrome, which
    is more forgiving, shows it fine. HLG's profile is a small parametric curve.
    """
    result, path = export(scene, "BLENDER", out_dir, "compat")
    if not check("FINISHED" in result, f"export for compatibility check: {result}"):
        return

    numbering = [
        (payload[12], payload[13])
        for marker, _length, payload in jpeg_segments(split_images(path)[0])
        if marker == 0xE2 and payload.startswith(b"ICC_PROFILE\0")
    ]
    check(
        numbering == [(i + 1, len(numbering)) for i in range(len(numbering))],
        f"base image ICC segments are numbered from 1 (got {numbering}; Blender "
        "5.3.0 writes 0 of 1, which macOS rejects)",
    )

    icc = gainmap_icc_size(path)
    check(
        icc < 4096,
        f"gain map ICC profile is {icc} bytes (none, or small; a PQ profile "
        "would be ~30 KB and macOS would reject the file)",
    )
    check_dual_metadata(path)

    if sys.platform == "darwin":
        import subprocess

        proc = subprocess.run(
            ["sips", "-g", "pixelWidth", path],
            capture_output=True, text=True,
        )
        check(
            "pixelWidth:" in proc.stdout and "<nil>" not in proc.stdout,
            f"macOS ImageIO can read the file (sips: {proc.stdout.strip().splitlines()[-1].strip()})",
        )


def test_loaded_image(scene, out_dir):
    """Export an image loaded from disk, not the render result."""
    src = os.path.join(out_dir, "source.png")
    scene.render.image_settings.file_format = "PNG"
    bpy.data.images["Render Result"].save_render(src, scene=scene)

    loaded = bpy.data.images.load(src)
    try:
        result, path = export(scene, "BLENDER", out_dir, "from_file")
        # export() targets the render result by name, so drive the operator
        # against the loaded datablock explicitly.
        result = bpy.ops.uhdr.export(image_name=loaded.name)
        path = os.path.join(out_dir, scene.uhdr_settings.file_name + ".jpg")
        check("FINISHED" in result, f"export of a file-backed image: {result}")
        check(os.path.isfile(path), "output file exists")
    finally:
        bpy.data.images.remove(loaded)


def test_save_dialog(scene, out_dir):
    """The operator behind Image > Save as UltraHDR, as the file browser runs it."""
    ops = addon.ops

    target = os.path.join(out_dir, "dialog", "shot.jpg")
    result = bpy.ops.uhdr.save_as(filepath=target, image_name="Render Result")
    check("FINISHED" in result, f"saves to the chosen path: {result}")
    check(os.path.isfile(target), "output file exists, in a new directory")

    for name, expected in (
        ("a.jpg", "a.jpg"), ("a.JPEG", "a.JPEG"), ("a.png", "a.jpg"),
        ("a", "a.jpg"), ("shot.0001", "shot.0001.jpg"),
    ):
        got = ops.with_jpg_extension(name)
        check(got == expected, f"file name {name} is saved as {got}")

    source = os.path.join(out_dir, "photo.jpg")
    image = bpy.data.images.new("Photo", 8, 8)
    try:
        image.filepath = source
        name = ops.default_file_name(bpy.context, image)
        check(name == "photo_ultrahdr.jpg",
              f"suggested name does not overwrite the source image (got {name})")
        check(ops.default_directory(bpy.context, image) == out_dir,
              "dialog opens in the source image's directory")
    finally:
        bpy.data.images.remove(image)


def test_quarantine_removal():
    """macOS's quarantine flag is looked up and cleared with its xattr tool."""
    import types

    encoder = addon.encoder
    calls = []

    def fake_run(argv, **_kwargs):
        calls.append(argv)
        return types.SimpleNamespace(returncode=fake_run.returncode)

    saved = encoder.platform, encoder.subprocess
    encoder.platform = types.SimpleNamespace(system=lambda: "Darwin")
    encoder.subprocess = types.SimpleNamespace(run=fake_run)
    try:
        fake_run.returncode = 1
        encoder._clear_quarantine("/x/bin/ultrahdr_app")
        check([c[1] for c in calls] == ["-p"], "no flag: nothing is removed")
        calls.clear()
        fake_run.returncode = 0
        encoder._clear_quarantine("/x/bin/ultrahdr_app")
        check(
            [c[1] for c in calls] == ["-p", "-dr"] and calls[-1][-1] == "/x/bin",
            "flag present: removed from the binary's directory",
        )
    finally:
        encoder.platform, encoder.subprocess = saved


def main():
    encoder = addon.encoder

    print("== resolving encoder ==")
    try:
        binary = encoder.resolve_binary()
    except encoder.EncoderNotFound as exc:
        print(f"  FAIL {exc}")
        return 1
    print(f"  ok   {binary}")
    ok, message = encoder.self_test(binary)
    if not check(ok, f"binary responds ({message if not ok else 'usage printed'})"):
        return 1

    out_dir = tempfile.mkdtemp(prefix="uhdr_test_")
    print(f"\n== scene ==\n  {out_dir}")
    scene = build_scene()
    bpy.ops.render.render(write_still=False)
    check(
        bpy.data.images.get("Render Result") is not None,
        "render produced a Render Result",
    )

    print("\n== Blender-graded mode ==")
    result, path = export(scene, "BLENDER", out_dir, "blender_mode")
    check("FINISHED" in result, f"operator returned {result}")
    if check(os.path.isfile(path), "output file exists"):
        size = os.path.getsize(path)
        check(size > 1024, f"output is {size} bytes")
        code, probe = encoder.probe(binary, path)
        check(code == 0, f"probe exit code {code}")
        check("boost" in probe.lower(), "file carries gain map metadata")
        print("    " + probe.replace("\n", "\n    "))
        check_gainmap_range(path)

    print("\n== Auto (linear) mode ==")
    result, path = export(scene, "AUTO", out_dir, "auto_mode")
    check("FINISHED" in result, f"operator returned {result}")
    if check(os.path.isfile(path), "output file exists"):
        code, probe = encoder.probe(binary, path)
        check(code == 0, f"probe exit code {code}")
        check("boost" in probe.lower(), "file carries gain map metadata")
        check_dual_metadata(path)

    print("\n== pixel plumbing ==")
    test_pixel_orientation(scene, out_dir)
    test_channel_order(scene, out_dir)

    print("\n== viewer compatibility (regression) ==")
    test_viewer_compatibility(scene, out_dir)

    print("\n== image loaded from disk ==")
    test_loaded_image(scene, out_dir)

    print("\n== macOS quarantine ==")
    test_quarantine_removal()

    print("\n== save dialog ==")
    test_save_dialog(scene, out_dir)

    print("\n== scene on an HDR display (regression) ==")
    test_hdr_scene_display(scene, out_dir)

    print("\n== scene settings restored ==")
    check(
        scene.render.image_settings.file_format == "PNG",
        "image_settings.file_format is back to the factory default "
        f"(got {scene.render.image_settings.file_format})",
    )
    check(
        scene.render.image_settings.color_management == "FOLLOW_SCENE",
        "image_settings.color_management restored",
    )
    check(
        scene.display_settings.display_device == "sRGB",
        f"scene display untouched (got {scene.display_settings.display_device})",
    )

    print()
    if FAILURES:
        print(f"FAILED: {len(FAILURES)} check(s)")
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    try:
        load_addon()
        code = main()
    except Exception:
        traceback.print_exc()
        code = 1
    sys.exit(code)
