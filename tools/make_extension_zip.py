#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Assemble the installable extension .zip.

Blender ships its own package builder, which also validates the manifest, so
that is used whenever a Blender executable can be found. CI runners without
Blender fall back to an equivalent pure-Python zip writer.

    python3 tools/make_extension_zip.py
    python3 tools/make_extension_zip.py --blender /path/to/blender
    python3 tools/make_extension_zip.py --require-binaries
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "blender_manifest.toml"

DEFAULT_EXCLUDES = ["__pycache__/", ".git", "*.zip"]

# Every platform the add-on claims to support, and the file expected for each.
EXPECTED_BINARIES = {
    "macos": "ultrahdr_app",
    "linux-x64": "ultrahdr_app",
    "linux-arm64": "ultrahdr_app",
    "windows-x64": "ultrahdr_app.exe",
}

# Standard install locations, checked when Blender is not on PATH.
BLENDER_CANDIDATE_GLOBS = [
    "/Applications/Blender.app/Contents/MacOS/Blender",
    "/usr/bin/blender",
    "/usr/local/bin/blender",
    r"C:\Program Files\Blender Foundation\Blender */blender.exe",
]


# Four ultrahdr_app binaries plus a little Python. Anything near this ceiling
# means something unintended got swept into the package -- a build tree, a
# downloaded toolchain, a Blender tarball sitting in the workspace.
DEFAULT_MAX_SIZE_MB = 64


def log(message: str) -> None:
    print(f"[package] {message}", flush=True)


def inspect_package(zip_path: Path, max_size_mb: float) -> None:
    """Report what dominates the package, and refuse to ship an implausible one.

    Blender's builder honours paths_exclude_pattern, but only for patterns that
    were actually anticipated; a stray large file in the source directory is
    packaged without complaint. Size is the one symptom that catches all of
    those at once.
    """
    with zipfile.ZipFile(zip_path) as archive:
        entries = sorted(
            archive.infolist(), key=lambda i: i.file_size, reverse=True
        )
    total_mb = zip_path.stat().st_size / (1024 * 1024)

    log(f"{zip_path.name}: {total_mb:.1f} MB, {len(entries)} entries")
    for info in entries[:5]:
        log(f"    {info.file_size / (1024 * 1024):>8.1f} MB  {info.filename}")

    if total_mb > max_size_mb:
        raise SystemExit(
            f"error: {zip_path.name} is {total_mb:.1f} MB, over the "
            f"{max_size_mb:.0f} MB sanity limit.\n"
            "Something unintended is being packaged - check the largest entries "
            "above against [build] paths_exclude_pattern in blender_manifest.toml.\n"
            "Pass --max-size-mb to raise the limit if the growth is genuine."
        )


def read_manifest() -> dict:
    if tomllib is not None:
        with MANIFEST.open("rb") as handle:
            return tomllib.load(handle)
    return _read_manifest_fallback(MANIFEST.read_text(encoding="utf-8"))


def _read_manifest_fallback(text: str) -> dict:
    """Pull just the fields this script needs, for Pythons without tomllib (<3.11).

    Blender's own builder parses the manifest properly whenever it is available;
    this only has to keep the fallback zip writer working, so it looks for the
    three values that writer uses rather than pretending to be a TOML parser.
    """
    import re

    def scalar(key: str, default: str) -> str:
        match = re.search(rf'^{key}\s*=\s*"([^"]*)"', text, re.MULTILINE)
        return match.group(1) if match else default

    excludes = DEFAULT_EXCLUDES
    block = re.search(r"paths_exclude_pattern\s*=\s*\[(.*?)\]", text, re.DOTALL)
    if block:
        found = re.findall(r'"([^"]*)"', block.group(1))
        if found:
            excludes = found

    return {
        "id": scalar("id", "extension"),
        "version": scalar("version", "0.0.0"),
        "name": scalar("name", "Extension"),
        "build": {"paths_exclude_pattern": excludes},
    }


def find_blender(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    env = os.environ.get("BLENDER")
    if env:
        return env
    found = shutil.which("blender")
    if found:
        return found
    for pattern in BLENDER_CANDIDATE_GLOBS:
        for candidate in sorted(glob.glob(pattern), reverse=True):
            if Path(candidate).is_file():
                return candidate
    return None


def report_binaries(strict: bool) -> None:
    """List which platform binaries are present, and optionally insist on all."""
    missing = []
    for subdir, name in EXPECTED_BINARIES.items():
        path = REPO_ROOT / "bin" / subdir / name
        if path.is_file():
            log(f"  {subdir:<12} {path.stat().st_size / 1024:>8.0f} KB")
        else:
            log(f"  {subdir:<12} MISSING")
            missing.append(subdir)
    if missing and strict:
        raise SystemExit(
            "error: missing binaries for " + ", ".join(missing) +
            "\nRun tools/build_binaries.py on each platform, or fetch the CI artifacts."
        )
    if missing:
        log("warning: the package will not work on the platforms listed as MISSING")


# --------------------------------------------------------------------------
# Blender-driven path
# --------------------------------------------------------------------------


def build_with_blender(blender: str, out_dir: Path, split: bool) -> list[Path]:
    argv = [
        blender, "--command", "extension", "build",
        "--source-dir", str(REPO_ROOT),
        "--output-dir", str(out_dir),
    ]
    if split:
        argv.append("--split-platforms")
    log(" ".join(argv))
    before = set(out_dir.glob("*.zip"))
    proc = subprocess.run(argv)
    if proc.returncode != 0:
        raise SystemExit(f"error: blender extension build failed ({proc.returncode})")
    return sorted(set(out_dir.glob("*.zip")) - before) or sorted(out_dir.glob("*.zip"))


def validate_with_blender(blender: str, zip_path: Path) -> None:
    argv = [blender, "--command", "extension", "validate", str(zip_path)]
    log(" ".join(argv))
    proc = subprocess.run(argv)
    if proc.returncode != 0:
        raise SystemExit(f"error: {zip_path.name} failed validation")


# --------------------------------------------------------------------------
# Fallback path
# --------------------------------------------------------------------------


def is_excluded(rel_path: Path, patterns: list[str]) -> bool:
    """Approximate gitignore matching, which is what the manifest documents."""
    posix = rel_path.as_posix()
    parts = rel_path.parts
    for pattern in patterns:
        anchored = pattern.startswith("/")
        pattern = pattern.lstrip("/")
        dir_only = pattern.endswith("/")
        pattern = pattern.rstrip("/")

        if anchored:
            if fnmatch.fnmatch(posix, pattern) or posix.startswith(pattern + "/"):
                return True
            continue

        # Unanchored patterns match at any depth, on a whole path component.
        for index, part in enumerate(parts):
            if not fnmatch.fnmatch(part, pattern):
                continue
            if dir_only and index == len(parts) - 1:
                continue  # Pattern names a directory; this is the file itself.
            return True
    return False


def build_with_zipfile(manifest: dict, out_dir: Path) -> list[Path]:
    patterns = manifest.get("build", {}).get(
        "paths_exclude_pattern", DEFAULT_EXCLUDES
    )
    name = f"{manifest['id']}-{manifest['version']}.zip"
    zip_path = out_dir / name

    log(f"writing {zip_path} (fallback writer, no manifest validation)")
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(REPO_ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            if is_excluded(rel, patterns):
                continue
            info = zipfile.ZipInfo.from_file(path, rel.as_posix())
            info.compress_type = zipfile.ZIP_DEFLATED
            # Blender restores the executable bit itself on first use, but keep
            # the mode honest for anyone unpacking the archive by hand.
            if os.access(path, os.X_OK):
                info.external_attr = (0o755 << 16) | 0o600
            with path.open("rb") as handle:
                archive.writestr(info, handle.read())
            count += 1
    log(f"packed {count} files")
    return [zip_path]


# --------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blender", help="path to a Blender executable")
    parser.add_argument(
        "--output-dir", type=Path, default=REPO_ROOT / "dist",
        help="where to write the .zip (default: dist/)",
    )
    parser.add_argument(
        "--split-platforms", action="store_true",
        help="emit one package per platform instead of a single universal zip",
    )
    parser.add_argument(
        "--require-binaries", action="store_true",
        help="fail if any platform's ultrahdr_app is missing",
    )
    parser.add_argument(
        "--no-blender", action="store_true",
        help="always use the fallback zip writer",
    )
    parser.add_argument(
        "--max-size-mb", type=float, default=DEFAULT_MAX_SIZE_MB,
        help=f"fail if the package exceeds this size (default: {DEFAULT_MAX_SIZE_MB} MB)",
    )
    args = parser.parse_args()

    manifest = read_manifest()
    args.output_dir.mkdir(parents=True, exist_ok=True)

    log(f"{manifest['name']} {manifest['version']}")
    log("bundled binaries:")
    report_binaries(args.require_binaries)

    blender = None if args.no_blender else find_blender(args.blender)
    if blender:
        log(f"using Blender at {blender}")
        packages = build_with_blender(blender, args.output_dir, args.split_platforms)
        for package in packages:
            validate_with_blender(blender, package)
    else:
        log("no Blender executable found; using the fallback writer")
        if args.split_platforms:
            log("warning: --split-platforms needs Blender; writing a single package")
        packages = build_with_zipfile(manifest, args.output_dir)

    for package in packages:
        inspect_package(package, args.max_size_mb)
    return 0


if __name__ == "__main__":
    sys.exit(main())
