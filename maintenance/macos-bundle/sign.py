#!/usr/bin/env python3
"""Inside-out code signing for Hamster.app (macOS bundle spike).

Signs every Mach-O file in the bundle from the deepest path outwards, then
signs the .app bundle itself.  Defaults to ad-hoc signing ("-") with the
hardened runtime and the entitlements required by CPython/libffi and bundled
third-party dylibs.  M2 will pass a Developer ID identity and notarize.

Usage:
    .venv/bin/python maintenance/macos-bundle/sign.py \
        --app build/macos/spikes/Hamster.app --hardened
"""

import argparse
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

MACHO_MAGICS = {
    b"\xcf\xfa\xed\xfe",  # MH_MAGIC_64 (little endian)
    b"\xce\xfa\xed\xfe",  # MH_MAGIC (little endian, 32-bit)
    b"\xfe\xed\xfa\xcf",  # big endian 64-bit
    b"\xfe\xed\xfa\xce",  # big endian 32-bit
    b"\xca\xfe\xba\xbe",  # FAT_MAGIC
    b"\xbe\xba\xfe\xca",  # FAT_CIGAM
}

ENTITLEMENTS = {
    "com.apple.security.cs.allow-unsigned-executable-memory": True,
    "com.apple.security.cs.disable-library-validation": True,
}


def is_macho(path):
    try:
        with open(path, "rb") as f:
            return f.read(4) in MACHO_MAGICS
    except OSError:
        return False


def sign_one(path, identity, hardened, entitlements=None):
    cmd = ["codesign", "--force", "--sign", identity]
    if identity == "-":
        cmd += ["--timestamp=none"]
    if hardened:
        cmd += ["--options", "runtime"]
    if entitlements:
        cmd += ["--entitlements", str(entitlements)]
    cmd.append(str(path))
    res = subprocess.run(cmd, text=True, capture_output=True)
    if res.returncode != 0:
        sys.stderr.write("codesign failed for {}\n{}\n{}\n".format(
            path, res.stdout, res.stderr))
        raise SystemExit(res.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app", required=True)
    parser.add_argument("--identity", default="-",
                        help="codesign identity (default: - ad-hoc)")
    parser.add_argument("--hardened", action="store_true",
                        help="add --options runtime and entitlements")
    parser.add_argument("--entitlements", default=None,
                        help="entitlements plist (default: built-in Python/libffi set)")
    parser.add_argument("--no-bundle", action="store_true",
                        help="only sign contained Mach-O files")
    args = parser.parse_args()

    app = Path(args.app).resolve()
    contents = app / "Contents"

    tmp = None
    entitlements = args.entitlements
    if args.hardened and not entitlements:
        tmp = tempfile.NamedTemporaryFile(suffix=".plist", delete=False)
        tmp.close()
        with open(tmp.name, "wb") as f:
            plistlib.dump(ENTITLEMENTS, f)
        entitlements = tmp.name

    try:
        machos = []
        for path in contents.rglob("*"):
            if path.is_symlink() or not path.is_file():
                continue
            if is_macho(path):
                machos.append(path)
        # inside-out: deepest / longest paths first
        machos.sort(key=lambda p: (len(p.parts), str(p)), reverse=True)

        for path in machos:
            sign_one(path, args.identity, args.hardened, entitlements)
        print("signed {} Mach-O files".format(len(machos)))

        if not args.no_bundle:
            # Sign the bundle itself; --identifier keeps the app id stable
            # regardless of the executable being a launcher script.
            cmd = ["codesign", "--force", "--sign", args.identity,
                   "--identifier", "org.gnome.Hamster"]
            if args.identity == "-":
                cmd += ["--timestamp=none"]
            if args.hardened:
                cmd += ["--options", "runtime"]
            if entitlements:
                cmd += ["--entitlements", entitlements]
            cmd.append(str(app))
            res = subprocess.run(cmd, text=True, capture_output=True)
            if res.returncode != 0:
                sys.stderr.write("bundle codesign failed:\n{}{}\n".format(
                    res.stdout, res.stderr))
                raise SystemExit(res.returncode)
            print("signed bundle {}".format(app))
    finally:
        if tmp:
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
