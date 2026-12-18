#!/usr/bin/env python3
"""Experimental BananaOS offline recovery. Verified backups required. --recover creates a new copy; never use a device."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import stat
import struct
import sys
from uuid import UUID
import zlib

S = 512
BOOT = 32768
DATA = 1212416
BASIC = UUID('EBD0A0A2-B9E5-4433-87C0-68B6B72699C7').bytes_le
LINUX = UUID('0FC63DAF-8483-4772-8E79-3D69D8477DE4').bytes_le
# SHA-256 of the whole unlisted area [64,32768), not just RKNS and FIT magic.
LOADERS = {
    '301577d95bd80f59da4ed378a14a4db7e27bad84288d35c1b509ca3dbb2d8af8': 18765,
    '079b96b8a1b65c3d6c1bffbf902430323c55435828b191932a6860b4abd4a690': 18765,
    '9ad74465c4da672d2a3161a27fc942fc7d11f764c0db33fa2f0789b70dc6301a': 18765,
    'f26a17d39dd09d0e12353e76cc80f475c553f5d7de17775fd1d9f2a5533b8e95': 18765,
    '260e3caf6bd2953173a6749104f44768888572fc8c2af8311397e094b4741ca4': 18765,
    '5c57ac45dc0f5b0b801ea949cfa2c4389728a968500bc053b7fc1efcd0621736': 18765,
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sectors(f, start, count=1):
    f.seek(start * S)
    data = f.read(count * S)
    require(len(data) == count * S, 'short image read')
    return data


def checksum(header):
    return zlib.crc32(header[:16] + bytes(4) + header[20:92])


def inspect(f, loader=None):
    length = os.fstat(f.fileno()).st_size
    end = length // S - 1
    require(length % S == 0 and end >= DATA + 32, 'truncated or unaligned image')
    mbr = sectors(f, 0)
    require(mbr[446] == 0 and mbr[450] == 0xee and mbr[462:] == bytes(48) + b'\x55\xaa'
            and struct.unpack_from('<II', mbr, 454) == (1, min(end, 0xffffffff)), 'not a protective MBR')
    primary, backup = sectors(f, 1), sectors(f, end)
    for lba, h in ((1, primary), (end, backup)):
        require(struct.unpack_from('<8sIIIIQQ', h) == (b'EFI PART', 65536, 92, checksum(h), 0, lba, end + 1 - lba)
                and not any(h[92:]), f'invalid GPT header or CRC at LBA {lba}')
        require(struct.unpack_from('<II', h, 80) == (128, 128), 'unsupported GPT entry geometry')
    first, last, guid, table = struct.unpack_from('<QQ16sQ', primary, 40)
    require(primary[40:72] == backup[40:72] and any(guid) and last == end - 33
            and struct.unpack_from('<Q', backup, 72)[0] == end - 32, 'inconsistent GPT copies or bounds')
    entries = sectors(f, 2, 32)
    mirror = sectors(f, end - 32, 32)
    for h, array in ((primary, entries), (backup, mirror)):
        require(zlib.crc32(array) == struct.unpack_from('<I', h, 88)[0], 'bad entry CRC at LBA 2 or backup')
    require(entries == mirror, 'GPT arrays disagree')
    expected = [(BASIC, BOOT, 163839, 4, 'boot'), (LINUX, 163840, 688127, 0, 'banana-root-a'),
                (LINUX, 688128, DATA - 1, 0, 'banana-root-b')]
    if any(entries[384:512]):
        data_end = struct.unpack_from('<Q', entries, 384 + 40)[0]
        require(loader is None and DATA <= data_end <= last and last - data_end < 2048, 'unexpected data extent')
        expected.append((BASIC, DATA, data_end, 0, 'banana-data'))
    else:
        require(last - DATA < 2048, 'missing data partition on expanded card')
    ids = {guid, bytes(16)}
    for i, (kind, start, stop, attrs, name) in enumerate(expected):
        typ, uid, a, b, flags, label = struct.unpack_from('<16s16sQQQ72s', entries, i * 128)
        require(uid not in ids and (typ, a, b, flags, label) ==
                (kind, start, stop, attrs, name.encode('utf-16le').ljust(72, b'\0')), f'unexpected partition {i+1}')
        ids.add(uid)
    require(not any(entries[len(expected) * 128:]), 'extra partition entries')
    gap = sectors(f, 64, BOOT - 64)
    if loader is None:
        old_first = LOADERS.get(hashlib.sha256(gap).hexdigest())
        require(old_first is not None, 'unknown or damaged Rockchip loader; do not repair')
    else:
        require(loader.startswith(b'RKNS') and loader.startswith(b'\xd0\x0d\xfe\xed', (16384 - 64) * S)
                and gap == loader.ljust(len(gap), b'\0'), 'image does not match the build loader')
        old_first = 64 + (len(loader) + S - 1) // S
    require(first in (34, old_first) and first <= BOOT, 'unsupported FirstUsableLBA')
    if table != 2:
        # #582: only the pointer moved. A real relocation over the FIT fails the loader hash above.
        require(loader is None and table == first - 32 and zlib.crc32(sectors(f, table, 32)) != zlib.crc32(entries),
                'ambiguous primary array location')
    return end, primary, backup


def normalize(f, state, loader):
    end, primary, backup = state
    for lba, original in ((end, backup), (1, primary)):
        h = bytearray(original)
        struct.pack_into('<Q', h, 40, 34)
        if lba == 1:
            struct.pack_into('<Q', h, 72, 2)
        struct.pack_into('<I', h, 16, checksum(h))
        f.seek(lba * S)
        f.write(h)
        f.flush()
        os.fsync(f.fileno())
        require(sectors(f, lba) == h, 'GPT readback mismatch')
    inspect(f, loader)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--recover', type=Path, metavar='NEW.img', help='save metadata and make a corrected copy')
    mode.add_argument('--build-loader', type=Path, help='build only: normalize a fresh genimage file in place')
    args = parser.parse_args()
    loader = args.build_loader.read_bytes() if args.build_loader else None
    require(stat.S_ISREG(args.image.lstat().st_mode), 'expected a regular offline image, not a device or link')
    with open(args.image, 'r+b' if loader is not None else 'rb',
              opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW)) as src:
        require(stat.S_ISREG(os.fstat(src.fileno()).st_mode), 'not a regular image')
        state = inspect(src, loader)
        end, h, _ = state
        first, table = struct.unpack_from('<Q24xQ', h, 40)
        print(f'{args.image}: primary entries {table}, FirstUsableLBA {first}, backup {end}')
        if first == 34:
            print('Already normalized; no changes.')
        elif loader is not None:
            normalize(src, state, loader)
        elif args.recover:
            dest = args.recover
            require(not os.path.lexists(dest), 'recovery destination already exists')
            with Path(str(dest) + '.gpt-backup').open('xb') as saved:
                saved.write(sectors(src, 0, BOOT))
                saved.write(sectors(src, end - 32, 33))
                saved.flush()
                os.fsync(saved.fileno())
            with dest.open('x+b') as out:
                src.seek(0)
                shutil.copyfileobj(src, out, 1024 * 1024)
                out.flush()
                require(inspect(out) == state, 'image changed during copy')
                normalize(out, state, None)
            print(f'Recovered {dest}; original unchanged.')
        else:
            print('Exposed layout; use --recover NEW.img on an offline copy.')


if __name__ == '__main__':
    try:
        os.umask(0o077)
        main()
    except (OSError, ValueError) as error:
        sys.exit(f'GPT refused: {error}')
