#!/usr/bin/env python3
"""
The Quarry Save Tool - view and manipulate save checkpoints

Combines parse_save.ps1, rollback.ps1 and fix_auth.ps1 into one Python tool.
"""
import struct
import json
import sys
import hashlib
from pathlib import Path
from typing import List, Dict, Tuple, Optional


class QuarrySave:
    """The Quarry save file parser and editor"""

    MAGIC = 0x53602673

    def __init__(self, path: str):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        self.sections: List[Dict] = []
        self.metadata: Optional[Dict] = None
        self._parse()

    def _read_fstring(self, offset: int) -> Tuple[str, int]:
        """Read FString and return (string, new offset)"""
        length = struct.unpack_from('<i', self.data, offset)[0]
        offset += 4

        if length == 0:
            return "", offset

        if length < 0:
            # UTF-16
            length = -length
            text = self.data[offset:offset + length * 2].decode('utf-16-le', errors='replace')
            offset += length * 2
            return text.rstrip('\x00'), offset

        # ANSI
        text = self.data[offset:offset + length].decode('latin1', errors='replace')
        offset += length
        return text.rstrip('\x00'), offset

    def _parse(self):
        """Parse save file structure"""
        magic = struct.unpack_from('<I', self.data, 0)[0]
        if magic != self.MAGIC:
            raise ValueError(f"Invalid magic: 0x{magic:08X} (expected 0x{self.MAGIC:08X})")

        version = struct.unpack_from('<i', self.data, 4)[0]
        json_len = struct.unpack_from('<i', self.data, 8)[0]

        # Parse JSON metadata
        json_bytes = self.data[12:12 + json_len - 1]
        self.metadata = json.loads(json_bytes.decode('utf-8'))

        # Parse checkpoints
        offset = 12 + json_len

        while offset + 20 < len(self.data) - 36:
            section_start = offset

            # index
            idx = struct.unpack_from('<i', self.data, offset)[0]
            offset += 4

            try:
                map_name, offset = self._read_fstring(offset)
                act_name, offset = self._read_fstring(offset)
            except:
                break

            if offset + 8 > len(self.data):
                break

            comp_len = struct.unpack_from('<i', self.data, offset)[0]
            uncomp_len = struct.unpack_from('<i', self.data, offset + 4)[0]
            offset += 8

            if comp_len <= 0 or comp_len > 50_000_000:
                break

            # compressedLen includes SerializeCompressed block + uncompressedLen field
            # So actual block size = comp_len - 4
            section_end = offset + comp_len - 4

            if section_end > len(self.data):
                break

            self.sections.append({
                'index': idx,
                'map': map_name,
                'act': act_name,
                'comp_len': comp_len,
                'uncomp_len': uncomp_len,
                'start': section_start,
                'end': section_end
            })

            offset = section_end

    def list_checkpoints(self):
        """Print list of all checkpoints"""
        print(f"\n=== Checkpoints in {self.path.name} ===\n")

        for i, section in enumerate(self.sections):
            print(f"{i:3d}: {section['map']:<24} {section['act']:<12} "
                  f"{section['comp_len']:8d} -> {section['uncomp_len']:9d}")

        print(f"\nTotal: {len(self.sections)}")
        print(f"\nCurrent chapter: {self.metadata.get('currentChapter')} / "
              f"{self.metadata.get('currentActName')}")
        print(f"Current character: {self.metadata.get('currentBaseCharacter')}")
        print()

    def rollback(self, keep_count: int, output_path: Optional[str] = None) -> str:
        """Rollback save to specified checkpoint"""
        if keep_count < 1 or keep_count > len(self.sections):
            raise ValueError(f"Invalid keep_count. File has {len(self.sections)} sections.")

        if output_path is None:
            output_path = str(self.path).replace('.sav', '_rolled.sav')

        print(f"\nCurrent save has {len(self.sections)} checkpoints")
        print(f"Keeping first {keep_count}, removing last {len(self.sections) - keep_count}")

        last_section = self.sections[keep_count - 1]
        print(f"\nNew final checkpoint: {last_section['map']} / {last_section['act']}")

        # Update JSON metadata
        new_meta = self.metadata.copy()
        new_meta['currentChapter'] = last_section['map']
        new_meta['currentActName'] = last_section['act']

        # Trim history to keep_count
        if 'history' in new_meta and isinstance(new_meta['history'], list):
            new_meta['history'] = new_meta['history'][:keep_count]

        new_json = json.dumps(new_meta, separators=(',', ':')).encode('utf-8') + b'\x00'
        new_json_len = len(new_json)

        # Build new file
        header = struct.pack('<III', self.MAGIC, struct.unpack_from('<i', self.data, 4)[0], new_json_len)
        sections_data = self.data[12 + struct.unpack_from('<i', self.data, 8)[0]:last_section['end']]

        # Trailer: u32(0) + 32 zero bytes
        trailer = struct.pack('<I', 0) + (b'\x00' * 32)

        new_data = header + new_json + sections_data + trailer

        # Calculate MD5
        filtered = bytes(b for b in new_data[:-32] if b != 0 and b < 0x80) + bytes(0x3F if b >= 0x80 else b for b in new_data[:-32] if b != 0)
        digest = hashlib.md5(filtered).hexdigest()

        # Replace last 32 bytes with digest
        new_data = new_data[:-32] + digest.encode('latin1')

        Path(output_path).write_bytes(new_data)

        print(f"\nSaved to: {output_path}")
        print(f"New digest: {digest}")

        return output_path

    def _fix_auth(self) -> str:
        """Calculate correct MD5 digest for current data"""
        # Take everything except last 32 bytes (digest)
        payload = self.data[:-32]

        # TheQuarry-Save-Auth algorithm:
        # 1. Remove all NUL bytes
        # 2. Replace all bytes >= 0x80 with 0x3F
        filtered = bytearray()
        for b in payload:
            if b == 0:
                continue
            if b >= 0x80:
                filtered.append(0x3F)
            else:
                filtered.append(b)

        return hashlib.md5(bytes(filtered)).hexdigest()

    def fix_auth(self, output_path: Optional[str] = None) -> str:
        """Recalculate and write correct MD5 digest"""
        if output_path is None:
            output_path = str(self.path).replace('.sav', '_fixed.sav')

        digest = self._fix_auth()
        new_data = self.data[:-32] + digest.encode('latin1')

        Path(output_path).write_bytes(new_data)

        print(f"\nFixed auth digest: {digest}")
        print(f"Saved to: {output_path}")

        return output_path


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description='The Quarry Save Tool - manage save checkpoints',
        epilog='Examples:\n'
               '  %(prog)s SaveGame2.sav --list\n'
               '  %(prog)s SaveGame2.sav --rollback 5\n'
               '  %(prog)s SaveGame2.sav --rollback 5 --output custom.sav\n'
               '  %(prog)s SaveGame2.sav --fix-auth\n',
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument('save_file', help='Path to .sav file')
    parser.add_argument('--list', action='store_true', help='Show all checkpoints')
    parser.add_argument('--rollback', type=int, metavar='N', help='Rollback to Nth checkpoint')
    parser.add_argument('--output', help='Output file (default: *_rolled.sav or *_fixed.sav)')
    parser.add_argument('--fix-auth', action='store_true', help='Recalculate MD5 digest')

    args = parser.parse_args()

    try:
        save = QuarrySave(args.save_file)

        if args.list:
            save.list_checkpoints()
        elif args.rollback is not None:
            save.rollback(args.rollback, args.output)
        elif args.fix_auth:
            save.fix_auth(args.output)
        else:
            # Default: show list
            save.list_checkpoints()

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
