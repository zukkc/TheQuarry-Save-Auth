#!/usr/bin/env python3
"""Verify or regenerate the trailing digest of a The Quarry PC save."""

import argparse
import hashlib
from pathlib import Path
import re
import sys

MAGIC = (0x53602673).to_bytes(4, "little")
AUTH_SIZE = 32
_HEX_DIGEST = re.compile(rb"[0-9a-fA-F]{32}")


def quarry_auth(body: bytes) -> str:
    """Return the lowercase MD5 digest of the transformed save body."""
    # Preserve the original reverse-engineered algorithm exactly.
    transformed = bytes((b if b < 0x80 else 0x3F) for b in body if b != 0)
    return hashlib.md5(transformed).hexdigest()


def split_save(data: bytes) -> tuple[bytes, bytes]:
    """Check basic container markers and return (body, stored digest).

    This is not a full parser or structural validation of the save.
    """
    if len(data) < len(MAGIC) + AUTH_SIZE:
        raise ValueError("File is too small to be a The Quarry save.")
    if not data.startswith(MAGIC):
        raise ValueError("Invalid The Quarry magic (expected 73 26 60 53).")
    body, stored = data[:-AUTH_SIZE], data[-AUTH_SIZE:]
    if _HEX_DIGEST.fullmatch(stored) is None:
        raise ValueError("Expected a trailing 32-character ASCII hexadecimal digest.")
    return body, stored


def verify_save(data: bytes) -> bool:
    """Check the exact lowercase digest; raise ValueError on invalid markers."""
    body, stored = split_save(data)
    return stored == quarry_auth(body).encode("ascii")


def repair_save(data: bytes) -> bytes:
    """Replace only the final 32 bytes; never modify the body."""
    body, _ = split_save(data)
    return body + quarry_auth(body).encode("ascii")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="input .sav file")
    parser.add_argument("output", type=Path, nargs="?",
                        help="new output path (default: INPUT_auth_fixed.sav)")
    parser.add_argument("--verify", action="store_true",
                        help="compare the stored and computed digest without writing")
    args = parser.parse_args(argv)
    if args.verify and args.output is not None:
        parser.error("--verify does not accept an output path")

    try:
        data = args.input.read_bytes()
        body, stored = split_save(data)
        computed = quarry_auth(body)
        if args.verify:
            print(f"Stored:   {stored.decode('ascii')}")
            print(f"Computed: {computed}")
            matches = stored == computed.encode("ascii")
            print("MATCH" if matches else "MISMATCH")
            return 0 if matches else 1

        dst = args.output if args.output is not None else args.input.with_name(
            args.input.stem + "_auth_fixed.sav"
        )
        # Exclusive creation protects existing files, including the input,
        # hard links and symlinks. No check-then-write race or overwrite flag.
        try:
            with dst.open("xb") as output:
                output.write(body + computed.encode("ascii"))
        except FileExistsError:
            raise ValueError(f"Output already exists; choose a new path: {dst}") from None
        print(f"Saved: {dst}")
        print(f"Auth:  {computed}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
