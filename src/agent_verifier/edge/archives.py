"""What is in archives and compressed files, so that a check sees the texts there too."""
import bz2
import io
import lzma
import re
import struct
import tarfile
import warnings
import zipfile
import zlib

MANY = 10_000                           # files in one archive
STEP = 65536
LOOSE = 64                              # bytes between two files of an archive that need no word: a checksum, or signs that fill up
FILL = re.compile(rb'\0*')
PIECE = re.compile(rb'x[\x01\x5e\x9c\xda]')     # how a compressed piece starts, such as a note in a picture or a page in a PDF


class Room:
    """How many bytes may still come out of a file. A small one can hold more than fits anywhere."""

    def __init__(self, size):
        self.left = size

    def read(self, f):
        data = f.read(self.left + 1)
        self.take(len(data))
        return data

    def take(self, size):
        self.left -= size
        if self.left < 0:
            raise ValueError('it holds too much')


# how a zip packs a file: not at all, with deflate or with bzip2
WAYS = {zipfile.ZIP_STORED: lambda: None, zipfile.ZIP_DEFLATED: lambda: zlib.decompressobj(-15), zipfile.ZIP_BZIP2: bz2.BZ2Decompressor}


def _entry(data, i, room):
    """What a file in a zip holds. ValueError where it does not say all that is there: Python takes the first part and leaves the rest."""
    begin = i.header_offset + 30 + sum(struct.unpack_from('<HH', data, i.header_offset + 26))
    packed, form = data[begin:begin + i.compress_size], WAYS.get(i.compress_type)
    if data[i.header_offset:i.header_offset + 4] != b'PK\3\4' or i.flag_bits & 1 or not form:
        raise ValueError('it cannot be read')
    way = form()
    out = way.decompress(packed, room.left + 1) if way else packed
    room.take(len(out))
    if way and (not way.eof or way.unused_data) or len(out) != i.file_size or zlib.crc32(out) != i.CRC:
        raise ValueError('it holds something else than it says')
    return out


def _zip(data, room):
    with warnings.catch_warnings(), zipfile.ZipFile(io.BytesIO(data)) as z:
        warnings.simplefilter('ignore')                 # one would name a file
        items = sorted(z.infolist(), key=lambda i: i.header_offset)
        if len(items) > MANY:
            raise ValueError('it holds too many files')
        starts, last = [i.header_offset for i in items], data.rindex(b'PK\5\6')
        ends = [i.header_offset + 30 + sum(struct.unpack_from('<HH', data, i.header_offset + 26)) + i.compress_size for i in items]
        # a file that was taken out can still be there, and one archive before another
        if any(start - end > LOOSE for start, end in zip([*starts, z.start_dir, len(data)], [0, *ends, last + 22 + len(z.comment)], strict=True)):
            raise ValueError('it holds more than it says')
        about = [z.comment, *(x for i in items for x in (i.filename.encode('utf-8', 'surrogateescape'), i.comment))]
        files = [(i.filename, _entry(data, i, room), i.is_dir()) for i in items]
        return about, [(name, inner) for name, inner, folder in files if inner or not folder]


def _tar(data, room):
    about, files = [], []
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as t:
        for i in t:
            if len(about) > 9 * MANY:
                raise ValueError('it holds too many files')
            about += [str(x).encode('utf-8', 'surrogateescape') for x in (i.name, i.linkname, i.uname, i.gname, *i.pax_headers.values())]
            files += [(i.name, room.read(t.extractfile(i)))] if i.isreg() else []
            if i.type not in tarfile.SUPPORTED_TYPES:
                raise ValueError('it holds a file of an unknown kind')
        if data[t.offset:].strip(b'\0'):                # it ends early, or another one follows
            raise ValueError('it holds more than it says')
    return about, files


def _alone(start):
    """A reader for a format that holds one file, in one piece or in several."""
    def read(data, room):
        name = data[10:].split(b'\0', 1)[0] if data[:2] == b'\x1f\x8b' and data[3:4] == b'\x08' else b''        # gzip can keep it
        out, at, many = [], 0, 0
        while at < len(data):
            packed, step, many = start(), 1024, many + 1
            while at < len(data) and not packed.eof:    # a step at a time, or each of many small parts would cost all that follows it
                out.append(packed.decompress(data[at:at + step], room.left + 1))
                room.take(len(out[-1]))
                at, step = min(at + step, len(data)), min(2 * step, 16 * STEP)
            if not packed.eof or many > MANY:
                raise ValueError('it is cut off, or holds too many parts')
            at = FILL.match(data, at - len(packed.unused_data)).end()
        return [name], [('content', b''.join(out))]
    return read


KINDS = ((0, b'PK\3\4', _zip), (0, b'PK\5\6', _zip), (257, b'ustar', _tar), (0, b'\x1f\x8b', _alone(lambda: zlib.decompressobj(31))),
         (0, b'BZh', _alone(bz2.BZ2Decompressor)), (0, b'\xfd7zXZ\0', _alone(lzma.LZMADecompressor)))


def inside(data, room):
    """(what it says of its files, [(name, bytes) of each file]) for an archive, or None for what is none, or none that can be read
    to its end. Then nobody knows what else it holds."""
    for at, sign, read in KINDS:
        if room.left >= 0 and data.startswith(sign, at):
            try:
                return read(data, room)
            except (ValueError, OSError, EOFError, RuntimeError, struct.error, zipfile.BadZipFile, tarfile.TarError, zlib.error, lzma.LZMAError):
                return None
    return None


def pieces(data, room):
    """The compressed pieces in other data, one after the other."""
    end, found = 0, []
    for m in PIECE.finditer(data):
        if m.start() < end or room.left <= 0:
            continue
        out, packed, at = [], zlib.decompressobj(), m.start()
        try:
            while at < len(data) and not packed.eof and room.left > 0:
                out.append(packed.decompress(packed.unconsumed_tail or data[at:at + STEP], room.left))
                room.left -= len(out[-1])
                at += 0 if packed.unconsumed_tail else STEP
        except zlib.error:
            continue
        end = min(at, len(data)) - len(packed.unused_data)
        found += [*out, b'\n']
    return b''.join(found)
