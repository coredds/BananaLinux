"""Model #582 both with a misplaced pointer and with entries written over the FIT."""
import hashlib
from pathlib import Path
import runpy
import struct
import tempfile
import unittest
import zlib

g = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'tools/banana-gpt.py'))
END = 1212455
FIRST = 18765


class Card(unittest.TestCase):
    def put(self, lba, data):
        self.f.seek(lba * 512)
        self.f.write(data)

    def header(self, lba, table):
        h = bytearray(512)
        struct.pack_into('<8sIIIIQQQQ16sQIII', h, 0, b'EFI PART', 65536, 92, 0, 0, lba, END + 1 - lba,
                         FIRST, END - 33, b'disk', table, 128, 128, zlib.crc32(self.entries))
        struct.pack_into('<I', h, 16, zlib.crc32(h[:92]))
        self.put(lba, h)

    def setUp(self):
        self.f = tempfile.TemporaryFile()
        self.addCleanup(self.f.close)
        self.f.truncate((END + 1) * 512)
        self.put(0, bytes(450) + b'\xee' + bytes(3) + struct.pack('<II', 1, END) + bytes(48) + b'\x55\xaa')
        self.entries = bytearray(16384)
        for i, (name, start, end) in enumerate([('boot', 32768, 163839), ('banana-root-a', 163840, 688127),
                                                ('banana-root-b', 688128, 1212415)]):
            struct.pack_into('<16s16sQQQ72s', self.entries, i * 128, g['LINUX' if i else 'BASIC'], name.encode(),
                             start, end, 0 if i else 4, name.encode('utf-16le'))
        self.tables()
        self.put(64, b'RKNS')
        self.put(16384, b'\xd0\x0d\xfe\xed')
        self.put(FIRST - 32, b'loader')
        self.loader = g['sectors'](self.f, 64, FIRST - 64)
        gap = g['sectors'](self.f, 64, 32768 - 64)
        g['LOADERS'][hashlib.sha256(gap).hexdigest()] = FIRST

    def tables(self):
        self.put(2, self.entries)
        self.put(END - 32, self.entries)
        self.header(1, 2)
        self.header(END, END - 32)

    def refresh(self):
        h = g['sectors'](self.f, 1)
        target = struct.unpack_from('<Q', h, 40)[0] - 32
        self.put(target, self.entries)
        return target

    def test_refresh(self):
        self.assertEqual(self.refresh(), 18733)
        self.header(1, 18733)
        with self.assertRaisesRegex(ValueError, 'loader'):
            g['inspect'](self.f)

    def test_build(self):
        g['normalize'](self.f, g['inspect'](self.f, self.loader), self.loader)
        self.assertEqual(self.refresh(), 2)
        g['inspect'](self.f)

    def test_pointer_only(self):
        self.header(1, 18733)
        g['normalize'](self.f, g['inspect'](self.f), None)
        _, h, b = g['inspect'](self.f)
        self.assertEqual(struct.unpack_from('<Q24xQ', h, 40), (34, 2))
        self.assertEqual(struct.unpack_from('<Q', b, 40)[0], 34)

    def test_refuse(self):
        for lba in (1, 2, END, END - 32, 16384):
            with self.subTest(lba=lba):
                original = g['sectors'](self.f, lba)
                self.put(lba, b'bad')
                with self.assertRaises(ValueError):
                    g['inspect'](self.f)
                self.put(lba, original)
        self.header(1, 64)
        with self.assertRaises(ValueError):
            g['inspect'](self.f)
        struct.pack_into('<Q', self.entries, 32, 64)
        self.tables()
        with self.assertRaisesRegex(ValueError, 'partition 1'):
            g['inspect'](self.f)


if __name__ == '__main__':
    unittest.main()
