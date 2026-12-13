#!/usr/bin/env python3
"""Release manifest: detects a partial / mixed upload of the project (stdlib only).

    python scripts/manifest.py make     # writes MANIFEST.sha256 (done when a release zip is built)
    python scripts/manifest.py verify   # CI runs this FIRST; exit 1 if any file is missing or different

Text files are hashed after CRLF->LF so Git's line-ending conversion on Windows cannot cause false alarms."""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "MANIFEST.sha256"
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "build", "dist", "dist-out", "dist-installer", "tools"}
SKIP_PREFIXES = ("packaging/bin/", "packaging/licenses/aria2/")   # created by the build workflow
SKIP_SUFFIXES = (".pyc", ".egg-info")


def digest(path: str) -> str:
    data = open(path, "rb").read()
    if b"\x00" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def walk() -> dict[str, str]:
    out = {}
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.endswith(".egg-info")]
        for f in files:
            full = os.path.join(base, f)
            rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
            if rel == NAME or f.endswith(SKIP_SUFFIXES) or rel.startswith(SKIP_PREFIXES):
                continue
            out[rel] = digest(full)
    return out


def version() -> str:
    try:
        for line in open(os.path.join(ROOT, "src", "odm", "__init__.py"), encoding="utf-8"):
            if line.startswith("__version__"):
                return line.split("=")[1].strip().strip('"')
    except OSError:
        pass
    return "unknown"


def make() -> int:
    files = walk()
    with open(os.path.join(ROOT, NAME), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f"# ODM {version()} release manifest: sha256 of every file (text normalised to LF)\n")
        for rel in sorted(files):
            fh.write(f"{files[rel]}  {rel}\n")
    print(f"wrote {NAME}: {len(files)} files, version {version()}")
    return 0


def verify() -> int:
    path = os.path.join(ROOT, NAME)
    if not os.path.exists(path):
        print(f"ERROR: {NAME} is missing - the upload is incomplete (upload the whole project incl. hidden files).")
        return 1
    expected = {}
    for line in open(path, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            h, rel = line.rstrip("\n").split("  ", 1)
            expected[rel] = h
    actual = walk()
    missing = sorted(set(expected) - set(actual))
    changed = sorted(r for r in expected if r in actual and actual[r] != expected[r])
    extra = sorted(set(actual) - set(expected))
    print(f"ODM installed version in this checkout: {version()}  |  manifest files: {len(expected)}")
    if extra:
        print(f"note: {len(extra)} file(s) not in the manifest (e.g. {extra[:3]})")
    if missing or changed:
        print(f"ERROR: this checkout does NOT match the release ({len(missing)} missing, {len(changed)} different).")
        for r in missing[:40]:
            print("  MISSING  ", r)
        for r in changed[:40]:
            print("  DIFFERENT", r)
        print("Re-upload the complete project from the release zip (including the hidden .github folder).")
        return 1
    print("OK: every file matches the release manifest.")
    return 0


if __name__ == "__main__":
    sys.exit({"make": make, "verify": verify}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: (print(__doc__), 2)[1])())
