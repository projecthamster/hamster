#!/usr/bin/env python3
"""Build a distributable Hamster-<version>-arm64.dmg from Hamster.app.

Milestone M2 of docs/macos-dmg-release.md.  v1 ships **ad-hoc signed** (no
Developer ID, no notarization); ``--identity`` is the single drop-in point
for a Developer ID later.

The script is intentionally small and uses only Apple tools (no
create-dmg/Homebrew):

  * stages a copy of the signed ``.app`` plus an ``/Applications`` symlink
    in a temporary folder (the input bundle is left untouched);
  * stamps the requested version into the staged copy's ``Info.plist`` if
    it differs (the worktree's git-describe version is not a release
    version) and re-signs the staged app inside-out with ``sign.py``;
  * creates a compressed HFS+ disk image with ``hdiutil create``
    (volume name ``Hamster <version>``), overwriting any previous output;
  * ad-hoc signs the DMG (``codesign -s -``, or ``--identity``);
  * writes ``<dmg>.sha256`` (``shasum -a 256`` format, basename only) and
    verifies the image and its signature.

Real releases pass the version checked by ``maintenance/release.py check``
(from VERSION/NEWS.md on a clean tag); the app built by ``collect.py`` in a
clean tag already has that version in ``Info.plist``, so no re-signing of
the staged copy happens then.  For dev builds an explicit version such as
``--version 3.0.3-dev`` is passed instead of relying on ``git describe``.

Usage:

    python3 maintenance/macos-bundle/dmg.py \
        --app build/macos/Hamster.app --version 3.0.3-dev
"""

import argparse
import hashlib
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SIGN_SCRIPT = Path(__file__).resolve().parent / "sign.py"
DEFAULT_APP = REPO_ROOT / "build" / "macos" / "Hamster.app"
DEFAULT_OUTDIR = REPO_ROOT / "build" / "macos"


def run(cmd, **kwargs):
    """Run a command, printing it on failure."""
    try:
        return subprocess.run(cmd, check=True, text=True,
                              capture_output=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        sys.stderr.write("command failed: {}\n".format(" ".join(map(str, cmd))))
        if exc.stdout:
            sys.stderr.write(exc.stdout)
        if exc.stderr:
            sys.stderr.write(exc.stderr)
        raise


def informative(cmd):
    """Run a command without raising; return (rc, stdout, stderr)."""
    res = subprocess.run(cmd, text=True, capture_output=True)
    return res.returncode, res.stdout, res.stderr


def version_arg(value):
    if not value or value.startswith("v"):
        raise argparse.ArgumentTypeError(
            "version must be given without the leading 'v'")
    if value != value.strip() or any(c.isspace() for c in value):
        raise argparse.ArgumentTypeError("version must not contain whitespace")
    if "/" in value or ":" in value:
        raise argparse.ArgumentTypeError(
            "version must not contain path separators or ':'")
    return value


def read_bundle_version(app):
    with open(app / "Contents" / "Info.plist", "rb") as f:
        info = plistlib.load(f)
    return info.get("CFBundleShortVersionString", "")


def write_bundle_version(app, version):
    plist = app / "Contents" / "Info.plist"
    with open(plist, "rb") as f:
        info = plistlib.load(f)
    info["CFBundleShortVersionString"] = version
    info["CFBundleVersion"] = version
    with open(plist, "wb") as f:
        plistlib.dump(info, f, sort_keys=False)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_dmg(app, version, output, volname, identity):
    app = app.resolve()
    output = output.resolve()
    if not (app / "Contents" / "Info.plist").is_file():
        raise SystemExit("not an app bundle: {}".format(app))

    # Verify the input bundle before doing anything (same check as §8).
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app)])
    print("verified input bundle signature: {}".format(app))

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="hamster-dmg-"))
    try:
        staged_app = staging / "Hamster.app"
        run(["ditto", str(app), str(staged_app)])
        # Never propagate download quarantine into the image.
        subprocess.run(["xattr", "-dr", "com.apple.quarantine", str(staged_app)],
                       check=False, text=True, capture_output=True)

        current = read_bundle_version(staged_app)
        if current != version:
            print("staging Info.plist version {!r} -> {!r}; re-signing staged app"
                  .format(current, version))
            write_bundle_version(staged_app, version)
            run([sys.executable, str(SIGN_SCRIPT), "--app", str(staged_app),
                 "--identity", identity, "--hardened"])
        else:
            print("Info.plist version matches: {}".format(version))
        run(["codesign", "--verify", "--deep", "--strict", "--verbose=2",
             str(staged_app)])

        os.symlink("/Applications", staging / "Applications")

        # Idempotent: replace any previous DMG and checksum.
        for stale in (output, Path(str(output) + ".sha256")):
            try:
                stale.unlink()
            except FileNotFoundError:
                pass

        # HFS+ keeps the /Applications symlink and is the traditional layout
        # for drag-install DMGs; UDZO is zlib-compressed read-only.
        run(["hdiutil", "create",
             "-volname", volname,
             "-srcfolder", str(staging),
             "-format", "UDZO",
             "-fs", "HFS+",
             "-ov",
             "-o", str(output)])

        sign_cmd = ["codesign", "--force", "--sign", identity]
        if identity == "-":
            sign_cmd.append("--timestamp=none")
        sign_cmd.append(str(output))
        run(sign_cmd)

        digest = sha256_file(output)
        checksum = Path(str(output) + ".sha256")
        checksum.write_text("{}  {}\n".format(digest, output.name))

        # Integrity checks: image CRC and the code signature we just added.
        run(["hdiutil", "verify", str(output)])
        rc, out, err = informative(
            ["codesign", "--verify", "--verbose=2", str(output)])
        if rc != 0:
            raise SystemExit("codesign --verify failed for {}:\n{}{}".format(
                output, out, err))

        size = output.stat().st_size
        print("DMG:     {}".format(output))
        print("size:    {:.1f} MB ({} bytes)".format(size / 1e6, size))
        print("sha256:  {}".format(digest))
        print("sha256 file: {}".format(checksum))
        rc, out, err = informative(
            ["codesign", "-dv", "--verbose=2", str(output)])
        for line in (out + err).splitlines():
            if line.startswith(("Identifier=", "Signature=", "CDHash=",
                                "TeamIdentifier=", "Format=", "CodeDirectory")):
                print("sign:    " + line)
        return output
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app", default=str(DEFAULT_APP),
                        help="signed Hamster.app (default: build/macos/Hamster.app)")
    parser.add_argument("--version", required=True, type=version_arg,
                        help="release version without leading 'v' (e.g. 3.0.3-dev)")
    parser.add_argument("--output", default=None,
                        help="output DMG path (default: "
                             "build/macos/Hamster-<version>-arm64.dmg)")
    parser.add_argument("--volname", default=None,
                        help="volume name (default: 'Hamster <version>')")
    parser.add_argument("--identity", default="-",
                        help="codesign identity for the DMG and re-signing "
                             "(default: - ad-hoc)")
    args = parser.parse_args()

    output = Path(args.output) if args.output else (
        DEFAULT_OUTDIR / "Hamster-{}-arm64.dmg".format(args.version))
    volname = args.volname or "Hamster {}".format(args.version)
    build_dmg(Path(args.app), args.version, output, volname, args.identity)


if __name__ == "__main__":
    main()
