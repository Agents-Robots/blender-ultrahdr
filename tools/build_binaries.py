#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fetch and compile libultrahdr's ``ultrahdr_app`` for the host platform.

Distribution packages are not an option here: no mainstream distro ships a
build with current UltraHDR encoding (libvips in apt, for instance, is compiled
without libultrahdr at all), so the add-on carries its own binary and this
script is how that binary is produced.

The result is statically linked -- including libjpeg-turbo, which libultrahdr
fetches and builds itself given -DUHDR_BUILD_DEPS=ON -- so the add-on ships one
file per platform with no runtime dependencies beyond the system C/C++ runtime.

    python3 tools/build_binaries.py                 # build for this machine
    python3 tools/build_binaries.py --check-only    # re-verify an existing binary
    python3 tools/build_binaries.py --jobs 8

On macOS both architectures are built and merged into one universal2 binary.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

LIBULTRAHDR_REPO = "https://github.com/google/libultrahdr.git"
LIBULTRAHDR_TAG = "v2.0.1"  # released 2026-08-10

# Kept in sync with encoder.platform_dir_name() in the add-on.
CMAKE_COMMON = [
    "-DCMAKE_BUILD_TYPE=Release",
    # Static everything: nothing to ship alongside the executable.
    "-DBUILD_SHARED_LIBS=OFF",
    # Downloads and builds libjpeg-turbo from source.
    "-DUHDR_BUILD_DEPS=ON",
    # This is the target that produces ultrahdr_app.
    "-DUHDR_BUILD_EXAMPLES=ON",
    "-DUHDR_BUILD_TESTS=OFF",
    "-DUHDR_BUILD_BENCHMARK=OFF",
    "-DUHDR_BUILD_FUZZERS=OFF",
    "-DUHDR_BUILD_JAVA=OFF",
    "-DUHDR_ENABLE_INSTALL=OFF",
    "-DUHDR_ENABLE_LOGS=OFF",
    "-DUHDR_ENABLE_INTRINSICS=ON",
    # We only ever write .jpg, so drop the HEIF/AVIF container support that is
    # on by default. Saves pulling in and linking libheif entirely.
    "-DUHDR_ENABLE_HEIF=OFF",
    # Write the gain map metadata in both forms. Readers that predate ISO 21496-1
    # (Android 14 and earlier) only understand the XMP one and show an ISO-only
    # file as plain SDR. XMP is off by default upstream because
    # it makes libultrahdr merge the per-channel gain ranges into one and compute
    # the gain map in the base image's gamut; see "Gain map metadata" in README.md.
    "-DUHDR_WRITE_ISO=ON",
    "-DUHDR_WRITE_XMP=ON",
    # Default is 8192, which would reject large stills.
    "-DUHDR_MAX_DIMENSION=16384",
]

MACOS_DEPLOYMENT_TARGET = "11.0"

# Shared libraries that are fine to depend on because every target system has
# them. Anything else linked dynamically means the build is not self-contained.
ALLOWED_DYLIB_PREFIXES = (
    "/usr/lib/",
    "/System/Library/",
)
ALLOWED_LINUX_SONAMES = {
    "linux-vdso.so.1",
    "libm.so.6",
    "libc.so.6",
    "libdl.so.2",
    "libpthread.so.0",
    "librt.so.1",
    "libgcc_s.so.1",
    "ld-linux-x86-64.so.2",
    "ld-linux-aarch64.so.1",
}


class BuildError(Exception):
    pass


def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def run(argv, cwd=None, env=None) -> None:
    log(" ".join(str(a) for a in argv))
    proc = subprocess.run(argv, cwd=cwd, env=env)
    if proc.returncode != 0:
        raise BuildError(f"command failed with exit code {proc.returncode}")


def capture(argv, cwd=None) -> str:
    """Run a command for its output, returning '' if it cannot be launched.

    Callers use this for optional inspection tools (otool, ldd, dumpbin,
    vswhere); a missing one should degrade to "no information", not crash the
    build with FileNotFoundError.
    """
    try:
        proc = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, errors="replace"
        )
    except OSError:
        return ""
    return (proc.stdout or "") + (proc.stderr or "")


# --------------------------------------------------------------------------
# Platform identification
# --------------------------------------------------------------------------


def platform_dir_name() -> str:
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Darwin":
        return "macos"
    if system == "Linux":
        if machine in ("x86_64", "amd64"):
            return "linux-x64"
        if machine in ("aarch64", "arm64"):
            return "linux-arm64"
    if system == "Windows":
        if machine in ("amd64", "x86_64"):
            return "windows-x64"
        if machine == "arm64":
            return "windows-arm64"
    raise BuildError(f"Unsupported host platform: {system} {platform.machine()}")


def executable_name() -> str:
    return "ultrahdr_app.exe" if platform.system() == "Windows" else "ultrahdr_app"


def output_path() -> Path:
    return REPO_ROOT / "bin" / platform_dir_name() / executable_name()


# --------------------------------------------------------------------------
# Source
# --------------------------------------------------------------------------


def fetch_source(src_dir: Path) -> None:
    if (src_dir / ".git").is_dir():
        log(f"source already present at {src_dir}")
        return
    src_dir.parent.mkdir(parents=True, exist_ok=True)
    run([
        "git", "clone",
        "--depth", "1",
        "--branch", LIBULTRAHDR_TAG,
        LIBULTRAHDR_REPO,
        str(src_dir),
    ])


# --------------------------------------------------------------------------
# Configure / build
# --------------------------------------------------------------------------


def cmake_configure(src_dir: Path, build_dir: Path, extra: list[str]) -> None:
    build_dir.mkdir(parents=True, exist_ok=True)
    argv = ["cmake", "-S", str(src_dir), "-B", str(build_dir)]
    if platform.system() != "Windows" and shutil.which("ninja"):
        argv += ["-G", "Ninja"]
    argv += CMAKE_COMMON + extra
    run(argv)


def cmake_build(build_dir: Path, jobs: int) -> None:
    argv = ["cmake", "--build", str(build_dir), "--config", "Release"]
    if jobs:
        argv += ["--parallel", str(jobs)]
    run(argv)


def find_built_executable(build_dir: Path) -> Path:
    name = executable_name()
    candidates = [build_dir / name, build_dir / "Release" / name]
    candidates += sorted(build_dir.rglob(name))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise BuildError(f"could not find {name} under {build_dir}")


def build_one(src_dir: Path, build_dir: Path, extra: list[str], jobs: int) -> Path:
    cmake_configure(src_dir, build_dir, extra)
    cmake_build(build_dir, jobs)
    return find_built_executable(build_dir)


# --------------------------------------------------------------------------
# Per-platform drivers
# --------------------------------------------------------------------------


def build_macos(src_dir: Path, work: Path, jobs: int) -> Path:
    """Build both architectures and merge them into one universal2 binary."""
    slices = []
    for arch in ("arm64", "x86_64"):
        log(f"building macOS {arch}")
        built = build_one(
            src_dir,
            work / f"build-{arch}",
            [
                f"-DCMAKE_OSX_ARCHITECTURES={arch}",
                f"-DCMAKE_OSX_DEPLOYMENT_TARGET={MACOS_DEPLOYMENT_TARGET}",
            ],
            jobs,
        )
        slices.append(built)

    merged = work / executable_name()
    run(["lipo", "-create", "-output", str(merged), *[str(s) for s in slices]])
    run(["strip", "-x", str(merged)])

    # lipo and strip both discard the linker's ad-hoc signature, and arm64
    # macOS refuses to execute an unsigned binary outright. Re-sign, or the
    # add-on dies with an opaque "Killed: 9" on Apple Silicon.
    run(["codesign", "--force", "--sign", "-", str(merged)])
    run(["xattr", "-c", str(merged)])
    return merged


def _require_static_libc() -> None:
    """Fail early and legibly when static glibc is missing.

    With BUILD_SHARED_LIBS=OFF, libultrahdr adds -static to ultrahdr_app itself
    (CMakeLists.txt: UHDR_ENABLE_STATIC_LINKING). That is exactly what we want --
    a fully static binary has no glibc version floor, so it runs on any distro --
    but it needs static glibc, which most distributions ship as a separate
    package. libultrahdr sets that variable with a plain set() rather than an
    option(), so -D cannot switch it off; installing the package is the only
    route. Without this check the build dies several minutes in with an opaque
    "cannot find -lc".
    """
    compiler = os.environ.get("CXX", "c++")
    found = capture([compiler, "-print-file-name=libc.a"]).strip()
    if os.path.isabs(found) and os.path.isfile(found):
        log(f"static libc: {found}")
        return
    raise BuildError(
        "static glibc not found, but libultrahdr links ultrahdr_app with -static.\n"
        "Install it, then retry:\n"
        "    dnf install glibc-static     # RHEL / AlmaLinux / Rocky / Fedora\n"
        "    apt install libc6-dev        # Debian / Ubuntu\n"
        "    pacman -S glibc              # Arch"
    )


def build_linux(src_dir: Path, work: Path, jobs: int) -> Path:
    """Build a fully static binary so any distro can run it."""
    _require_static_libc()
    built = build_one(
        src_dir,
        work / "build",
        [
            "-DCMAKE_CXX_FLAGS=-static-libstdc++ -static-libgcc",
            "-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc",
        ],
        jobs,
    )
    merged = work / executable_name()
    shutil.copy2(built, merged)
    if shutil.which("strip"):
        run(["strip", str(merged)])
    return merged


def _vs_installation_path() -> Path | None:
    """Root of the newest Visual Studio install carrying the C++ toolset."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / (
        "Microsoft Visual Studio/Installer/vswhere.exe"
    )
    if not vswhere.is_file():
        return None
    out = capture([
        str(vswhere), "-latest", "-products", "*",
        "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property", "installationPath",
    ]).strip()
    return Path(out) if out and Path(out).is_dir() else None


def _find_dumpbin() -> str | None:
    """Locate dumpbin.exe, which lives in the MSVC toolset rather than on PATH."""
    on_path = shutil.which("dumpbin")
    if on_path:
        return on_path
    root = _vs_installation_path()
    if root is None:
        return None
    matches = sorted(root.glob("VC/Tools/MSVC/*/bin/Host*/*/dumpbin.exe"))
    return str(matches[-1]) if matches else None


def _describe_visual_studio() -> str:
    """Report the installed Visual Studio, for legible logs when configure fails."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / (
        "Microsoft Visual Studio/Installer/vswhere.exe"
    )
    if not vswhere.is_file():
        return "vswhere not found"
    out = capture([
        str(vswhere), "-latest", "-products", "*",
        "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property", "catalog_productDisplayVersion",
    ]).strip()
    return out or "no instance with the C++ toolset found"


def build_windows(src_dir: Path, work: Path, jobs: int) -> Path:
    """Build against the static CRT so no VC++ redistributable is needed.

    The generator is deliberately left unset. CMake picks its default by asking
    the Visual Studio Setup API what is actually installed, which is exactly the
    answer we want; naming a version instead ("Visual Studio 17 2022") breaks
    the moment the build machine -- or a CI runner image -- moves to a newer
    Visual Studio, with "could not find any instance of Visual Studio".
    """
    arch = "ARM64" if platform.machine().lower() == "arm64" else "x64"
    log(f"visual studio: {_describe_visual_studio()}")
    built = build_one(
        src_dir,
        work / "build",
        [
            "-A", arch,
            "-DCMAKE_POLICY_DEFAULT_CMP0091=NEW",
            "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded",
        ],
        jobs,
    )
    merged = work / executable_name()
    shutil.copy2(built, merged)
    return merged


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------


def check_self_contained(binary: Path) -> None:
    """Fail the build if the binary needs anything beyond system libraries."""
    system = platform.system()
    offenders = []

    if system == "Darwin":
        # otool emits one "<path>:" header per architecture in a universal
        # binary and indents the actual dependencies with a tab.
        for line in capture(["otool", "-L", str(binary)]).splitlines():
            if not line.startswith(("\t", " ")):
                continue
            dep = line.strip().split(" ")[0]
            if dep and not dep.startswith(ALLOWED_DYLIB_PREFIXES):
                offenders.append(dep)
    elif system == "Linux":
        for line in capture(["ldd", str(binary)]).splitlines():
            line = line.strip()
            # A fully static binary reports "not a dynamic executable"; older
            # ldd says "statically linked". Either way there is nothing to check.
            if not line or "statically linked" in line or "not a dynamic" in line:
                continue
            # Two shapes here: "libc.so.6 => /lib64/libc.so.6 (0x...)" and, for
            # the dynamic loader and the vDSO, a bare "/lib64/ld-linux-x86-64.so.2
            # (0x...)" with no arrow. Compare basenames so both forms match.
            soname = os.path.basename(line.split("=>")[0].strip().split(" ")[0])
            if soname and soname not in ALLOWED_LINUX_SONAMES:
                offenders.append(soname)
    elif system == "Windows":
        # dumpbin ships inside the MSVC toolset, not on the default PATH, so it
        # is only reachable from a developer shell unless we go and find it.
        dumpbin = _find_dumpbin()
        if dumpbin is None:
            log(
                "WARNING: dumpbin not found, cannot confirm the binary is "
                "self-contained. Install the Visual Studio C++ workload, or run "
                "from a developer command prompt, to enable this check."
            )
            return
        for line in capture([dumpbin, "/dependents", str(binary)]).splitlines():
            dll = line.strip()
            lowered = dll.lower()
            # A static CRT build should import nothing but system DLLs.
            if lowered.endswith(".dll") and lowered.startswith(
                ("msvcp", "vcruntime", "msvcr", "libjpeg", "jpeg", "uhdr", "libheif")
            ):
                offenders.append(dll)

    if offenders:
        raise BuildError(
            "binary is not self-contained; unexpected dynamic dependencies:\n  "
            + "\n  ".join(sorted(set(offenders)))
        )
    log("dependency check passed: no non-system dynamic libraries")


def check_architectures(binary: Path) -> None:
    if platform.system() != "Darwin":
        return
    out = capture(["lipo", "-archs", str(binary)]).split()
    missing = {"arm64", "x86_64"} - set(out)
    if missing:
        raise BuildError(f"universal binary is missing slices: {sorted(missing)}")
    log(f"architectures: {' '.join(out)}")


def smoke_test(binary: Path) -> None:
    """Encode a synthetic gradient and read the gain map metadata back.

    Catches the failure mode where the binary links and runs but the encoder
    itself is broken -- which a plain --help check would sail straight past.
    """
    width, height = 64, 64
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        raw = tmp_path / "hdr.raw"
        jpeg = tmp_path / "out.jpg"

        # A horizontal HLG ramp, packed RGBA1010102 exactly as the add-on does.
        with raw.open("wb") as handle:
            for _ in range(height):
                row = bytearray()
                for x in range(width):
                    value = int(x * 1023 / (width - 1))
                    packed = value | (value << 10) | (value << 20) | (3 << 30)
                    row += struct.pack("<I", packed)
                handle.write(row)

        run([
            str(binary), "-m", "0",
            "-p", str(raw), "-w", str(width), "-h", str(height),
            "-a", "5", "-t", "1", "-C", "2", "-R", "1",
            "-q", "90", "-Q", "90", "-z", str(jpeg),
        ])
        if not jpeg.is_file() or jpeg.stat().st_size == 0:
            raise BuildError("smoke test produced no output file")

        probe = capture([str(binary), "-m", "1", "-j", str(jpeg), "-P"])
        if "boost" not in probe.lower():
            raise BuildError(f"encoded file has no gain map metadata:\n{probe}")

        # The probe prefers ISO 21496-1 and would not notice the XMP missing.
        data = jpeg.read_bytes()
        for name, needle in (
            ("ISO 21496-1", b"urn:iso:std:iso:ts:21496:-1\0"),
            ("XMP", b"hdrgm:GainMapMax="),
        ):
            if needle not in data:
                raise BuildError(f"encoded file has no {name} gain map metadata")

        if platform.system() == "Darwin":
            # ImageIO is stricter than most decoders, and this is the only place
            # CI runs on macOS.
            sips = capture(["sips", "-g", "pixelWidth", str(jpeg)])
            if f"pixelWidth: {width}" not in sips:
                raise BuildError(f"macOS ImageIO cannot read the file:\n{sips}")
        log("smoke test passed: encoded and probed a gain map")


def verify(binary: Path) -> None:
    check_architectures(binary)
    check_self_contained(binary)
    smoke_test(binary)


# --------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--jobs", type=int, default=os.cpu_count() or 4,
        help="parallel compile jobs",
    )
    parser.add_argument(
        "--work-dir", type=Path, default=REPO_ROOT / "build",
        help="scratch directory for the checkout and object files",
    )
    parser.add_argument(
        "--check-only", action="store_true",
        help="skip building and only verify the binary already in bin/",
    )
    parser.add_argument(
        "--keep-source", action="store_true",
        help="reuse an existing checkout instead of failing on a tag mismatch",
    )
    args = parser.parse_args()

    target = output_path()

    try:
        if args.check_only:
            if not target.is_file():
                raise BuildError(f"nothing to check: {target} does not exist")
            verify(target)
            log(f"OK: {target}")
            return 0

        if not shutil.which("cmake"):
            raise BuildError("cmake is required and was not found on PATH")
        if not shutil.which("git"):
            raise BuildError("git is required and was not found on PATH")

        work = args.work_dir
        src_dir = work / f"libultrahdr-{LIBULTRAHDR_TAG}"
        fetch_source(src_dir)

        system = platform.system()
        if system == "Darwin":
            built = build_macos(src_dir, work, args.jobs)
        elif system == "Linux":
            built = build_linux(src_dir, work, args.jobs)
        elif system == "Windows":
            built = build_windows(src_dir, work, args.jobs)
        else:
            raise BuildError(f"unsupported platform: {system}")

        verify(built)

        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, target)
        if system != "Windows":
            target.chmod(0o755)
        if system == "Darwin":
            # copy2 preserves the signature, but re-sign defensively so the
            # shipped file is never the unsigned one.
            run(["codesign", "--force", "--sign", "-", str(target)])
        log(f"installed {target} ({target.stat().st_size / 1024:.0f} KB)")
        return 0

    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
