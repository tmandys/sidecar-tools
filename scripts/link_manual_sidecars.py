"""Prepare independent RAW copies (or optional symlinks) for manual sidecar tests."""
import os
import argparse
import shutil
import hashlib
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--copy", dest="copy", action="store_true", help="Create independent RAW copies (default).")
    mode.add_argument("--symlink", dest="copy", action="store_false", help="Create relative symlinks; may not work in PhotoLab.")
    parser.set_defaults(copy=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    source = root / "tests/fixtures/images/Horse.CR2"
    if not source.is_file():
        raise SystemExit(f"Missing RAW fixture: {source}")
    folders = sorted((root / "manual-tests/minimal-sidecars").iterdir())
    count = 0
    for folder in folders:
        if not folder.is_dir() or not (folder / "Horse.CR2.dop").is_file():
            continue
        link = folder / "Horse.CR2"
        # Windows reparse points require native separators in their target.
        target = os.path.relpath(source, folder)
        if args.copy:
            if link.is_symlink():
                existing = os.readlink(link)
                if os.path.normcase(os.path.normpath(existing)) != os.path.normcase(os.path.normpath(target)):
                    raise SystemExit(f"Unexpected existing symlink: {link}")
                link.unlink()
            if not link.exists():
                shutil.copyfile(source, link)
            if link.samefile(source):
                raise SystemExit(f"Expected an independent copy: {link}")
            if hashlib.sha256(link.read_bytes()).digest() != hashlib.sha256(source.read_bytes()).digest():
                raise SystemExit(f"Existing copy differs from the fixture; left unchanged: {link}")
            count += 1
            continue
        if link.is_symlink():
            existing = os.readlink(link)
            if os.name == "nt" and existing == Path(target).as_posix() and existing != target:
                # Repair only the exact malformed target emitted by the old script.
                # unlink removes the symlink, never the source RAW.
                link.unlink()
            elif Path(existing).is_absolute() or not link.samefile(source):
                raise SystemExit(f"Unexpected existing symlink: {link}")
        elif link.exists():
            raise SystemExit(f"Refusing to overwrite an existing file: {link}")
        if not link.is_symlink():
            try:
                link.symlink_to(target)
            except OSError as exc:
                if getattr(exc, "winerror", None) == 1314:
                    raise SystemExit(
                        "Windows denied symlink creation. Enable Developer Mode or run "
                        "this script from an Administrator terminal, then retry."
                    ) from exc
                raise
        if not link.is_symlink() or not link.samefile(source):
            raise SystemExit(f"Symlink verification failed: {link}")
        count += 1
    print(f"Verified {count} " + ("independent RAW copies." if args.copy else "relative RAW symlinks."))


if __name__ == "__main__":
    main()
