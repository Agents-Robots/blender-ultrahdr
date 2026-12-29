# SPDX-License-Identifier: GPL-3.0-or-later
"""Locating and driving the bundled ``ultrahdr_app`` executable.

The encoder runs as a separate process rather than through ctypes on purpose: a
fault inside libultrahdr then cannot take Blender (and an unsaved render) down
with it.
"""

import os
import platform
import subprocess

# libultrahdr raw pixel format codes (ultrahdr_app -a / -b).
FMT_P010 = 0
FMT_YUV420 = 1
FMT_RGBA8888 = 3
FMT_RGBA_HALF_FLOAT = 4
FMT_RGBA1010102 = 5

# Colour transfer codes (ultrahdr_app -t).
CT_LINEAR = 0
CT_HLG = 1
CT_PQ = 2

# Colour gamut codes (ultrahdr_app -c / -C).
CG_BT709 = 0
CG_DISPLAY_P3 = 1
CG_BT2100 = 2

# Colour range codes (ultrahdr_app -R).
CR_LIMITED = 0
CR_FULL = 1


class EncoderNotFound(Exception):
    """No usable ultrahdr_app binary could be located."""


class EncoderError(Exception):
    """ultrahdr_app ran but reported a failure."""


def platform_dir_name():
    """Name of the bin/ subdirectory holding this machine's binary.

    Returns None on platforms we do not ship a build for.
    """
    system = platform.system()
    machine = platform.machine().lower()

    if system == "Darwin":
        # One universal2 binary covers both Apple Silicon and Intel.
        return "macos"
    if system == "Linux":
        if machine in ("x86_64", "amd64"):
            return "linux-x64"
        if machine in ("aarch64", "arm64"):
            return "linux-arm64"
        return None
    if system == "Windows":
        if machine in ("amd64", "x86_64"):
            return "windows-x64"
        if machine == "arm64":
            return "windows-arm64"
        return None
    return None


def executable_name():
    return "ultrahdr_app.exe" if platform.system() == "Windows" else "ultrahdr_app"


def bundled_binary_path():
    """Path to the binary shipped inside this add-on, or None if unsupported."""
    subdir = platform_dir_name()
    if subdir is None:
        return None
    return os.path.join(os.path.dirname(__file__), "bin", subdir, executable_name())


def _subprocess_kwargs():
    kwargs = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if platform.system() == "Windows":
        # Keep a console window from flashing up on every export.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _ensure_executable(path):
    """Restore the executable bit.

    Blender unpacks extensions with Python's zipfile, which drops permission
    bits, so a freshly installed add-on always has a non-executable binary.
    """
    if platform.system() == "Windows":
        return
    try:
        mode = os.stat(path).st_mode
        if not mode & 0o111:
            os.chmod(path, mode | 0o755)
    except OSError:
        pass


def _clear_quarantine(path):
    """Best-effort removal of macOS's com.apple.quarantine flag.

    Needed when the user unpacked the add-on with Finder rather than letting
    Blender install it; Gatekeeper otherwise refuses to execute the binary.
    """
    if platform.system() != "Darwin":
        return
    # Through the command line tool: Python has os.getxattr() on Linux only.
    xattr = "/usr/bin/xattr"
    try:
        probe = subprocess.run(
            [xattr, "-p", "com.apple.quarantine", path], **_subprocess_kwargs()
        )
        if probe.returncode != 0:
            return  # Attribute absent: nothing to do.
        subprocess.run(
            [xattr, "-dr", "com.apple.quarantine", os.path.dirname(path)],
            **_subprocess_kwargs(),
        )
    except OSError:
        pass


def resolve_binary(override=""):
    """Return a ready-to-run ultrahdr_app path.

    ``override`` is the add-on preference pointing at a system install; when it
    is empty the bundled binary is used.
    """
    if override:
        path = bpy_abspath(override)
        if not os.path.isfile(path):
            raise EncoderNotFound(
                f"The ultrahdr_app override path does not exist: {path}"
            )
    else:
        path = bundled_binary_path()
        if path is None:
            raise EncoderNotFound(
                f"No ultrahdr_app build is bundled for {platform.system()} "
                f"{platform.machine()}. Build one with tools/build_binaries.py and "
                f"point the add-on preferences at it."
            )
        if not os.path.isfile(path):
            raise EncoderNotFound(
                f"The bundled ultrahdr_app binary is missing: {path}\n"
                f"Run tools/build_binaries.py, or download a release build."
            )

    _ensure_executable(path)
    _clear_quarantine(path)
    return path


def bpy_abspath(path):
    """Resolve Blender's // relative paths without importing bpy at module scope."""
    import bpy

    return os.path.abspath(bpy.path.abspath(path))


def self_test(binary):
    """Run the binary with no arguments and confirm it prints its usage text.

    Returns (ok, message).
    """
    try:
        proc = subprocess.run([binary], **_subprocess_kwargs())
    except OSError as exc:
        return False, f"{type(exc).__name__}: {exc}"
    output = (proc.stdout or "") + (proc.stderr or "")
    if "Usage" in output or "usage" in output:
        return True, "ultrahdr_app responds correctly"
    return False, output.strip()[:400] or f"exit code {proc.returncode}, no output"


# Limits of the gain map for Blender-graded exports, as HDR / SDR ratios. The map's
# 8-bit steps are spread over the range found in the image, so without limits a few
# extreme pixels cost the whole image precision. Blender's HLG views peak at 1000 of
# 203 nits, about 4.9 times SDR white; the maximum leaves room for saturated colours,
# whose single channels go higher.
MIN_CONTENT_BOOST = 0.5
MAX_CONTENT_BOOST = 8.0


def build_encode_argv(
    binary,
    output_path,
    width,
    height,
    hdr_raw_path,
    hdr_fmt,
    hdr_transfer,
    hdr_gamut,
    hdr_range,
    sdr_jpeg_path=None,
    sdr_gamut=CG_BT709,
    sdr_quality=95,
    gainmap_quality=95,
    gainmap_downsample=1,
    multi_channel_gainmap=True,
):
    """Assemble the ultrahdr_app command line.

    With ``sdr_jpeg_path`` this is libultrahdr's encoding scenario 2 (raw HDR
    intent + already-compressed SDR intent); without it, scenario 0 (HDR only,
    SDR derived by libultrahdr's tone mapper).
    """
    argv = [
        binary,
        "-m", "0",
        "-p", hdr_raw_path,
        "-w", str(width),
        "-h", str(height),
        "-a", str(hdr_fmt),
        "-t", str(hdr_transfer),
        "-C", str(hdr_gamut),
        "-R", str(hdr_range),
    ]
    if sdr_jpeg_path:
        argv += [
            "-i", sdr_jpeg_path, "-c", str(sdr_gamut),
            "-k", str(MIN_CONTENT_BOOST), "-K", str(MAX_CONTENT_BOOST),
        ]
    else:
        # Only meaningful when libultrahdr encodes the base image itself.
        argv += ["-q", str(sdr_quality), "-c", str(sdr_gamut)]
    argv += [
        "-Q", str(gainmap_quality),
        "-s", str(gainmap_downsample),
        "-M", "1" if multi_channel_gainmap else "0",
        "-D", "1",          # 'best quality' preset
        "-z", output_path,
    ]
    return argv


def run(argv):
    """Run ultrahdr_app, raising EncoderError with its own diagnostics on failure."""
    try:
        proc = subprocess.run(argv, **_subprocess_kwargs())
    except OSError as exc:
        raise EncoderError(f"Could not launch ultrahdr_app: {exc}") from exc

    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        # libultrahdr's own error strings are specific and worth showing verbatim.
        raise EncoderError(_last_lines(output) or f"exit code {proc.returncode}")
    return output


def probe(binary, jpeg_path):
    """Read back gain map metadata from an encoded file. Used by the tests."""
    proc = subprocess.run(
        [binary, "-m", "1", "-j", jpeg_path, "-P"], **_subprocess_kwargs()
    )
    return proc.returncode, ((proc.stdout or "") + (proc.stderr or "")).strip()


def _last_lines(text, count=6):
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-count:])
