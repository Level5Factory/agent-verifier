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
LOOSE = 64                              # bytes in which an archive may keep more of a file than its name, such as its time and owner
ODD = 24                                # bytes there that are no text, such as those of a time
LONG = 4096                             # signs in a name
FILL = re.compile(rb'\0*')
STRANGE = re.compile(rb'[\1-\x08\x0b\x0e-\x1f\x7f]|(?:[^\0]\0){3}')           # what no name or comment in UTF-8 has, but a time does, or another encoding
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


def _told(data):
    """What an archive says beside its files. ValueError where that is no text, as nobody would see what else is kept there."""
    if len(data) - len(data.decode('utf-8', 'ignore').encode()) > ODD:
        raise ValueError('it holds more than it says')
    return data


def _words(data):
    """A name or a comment. An error where it is not in UTF-8, as no word in it would be found."""
    data.decode()
    return data


def _listed(data, z, items):
    """The end of the list of files in a zip. ValueError where another record follows that can hold any data."""
    at, end = z.start_dir, data.rindex(b'PK\5\6')
    for _ in items:
        at += 46 + sum(struct.unpack_from('<3H', data, at + 28))
    more = data[at:end]                                 # a large archive has two more records there, whose length is known
    if more and (len(more) != 76 or more[:4] != b'PK\6\6' or more[56:60] != b'PK\6\7'):
        raise ValueError('it holds more than it says')
    return end + 22 + len(z.comment)


def _same(data, i):
    """Whether what stands before a file in a zip gives the sum and the sizes of the list, or says that they follow later."""
    return all(x in (y, 0, 2**32 - 1) for x, y in zip(struct.unpack_from('<3L', data, i.header_offset + 14), (i.CRC, i.compress_size, i.file_size), strict=True))


# how a zip packs a file: not at all, with deflate or with bzip2
WAYS = {zipfile.ZIP_STORED: lambda: None, zipfile.ZIP_DEFLATED: lambda: zlib.decompressobj(-15), zipfile.ZIP_BZIP2: bz2.BZ2Decompressor}


def _name(name):
    """The name of a file in a zip as bytes. Python takes one for cp437 that does not say that it is UTF-8. ValueError where it is
    neither, as no word in it would be found."""
    return name.encode() if name.isascii() else name.encode('cp437').decode().encode()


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
        about, end, names = [_words(z.comment)], 0, [i.orig_filename.encode() if i.flag_bits & 0x800 else _name(i.orig_filename) for i in items]
        for i, after in zip(items, [*(i.header_offset for i in items[1:]), z.start_dir], strict=False):
            last, start, (name, more) = end, i.header_offset + 30, struct.unpack_from('<HH', data, i.header_offset + 26)
            if data[start:start + name] != i.orig_filename.encode('utf-8' if i.flag_bits & 0x800 else 'cp437') or '\0' in i.orig_filename:
                raise ValueError('it gives a file two names')               # and most programs show only one of them
            extra = [x.strip(b'\0') for x in (data[start + name:start + name + more], i.extra)]
            end = start + name + more + i.compress_size
            sums = [sign + struct.pack(form, i.CRC, i.compress_size, i.file_size) for sign in (b'PK\7\x08', b'') for form in ('<3L', '<L2Q')]
            # a file that was taken out can still be there: only the sums of this one, and zeros, may follow it. And where two files
            # share their bytes, a small archive could hold very many large ones
            between = next((data[end + len(x):after] for x in sums if i.flag_bits & 8 and data.startswith(x, end)), data[end:after])
            if between.strip(b'\0') or i.header_offset < last or max(map(len, extra)) > LOOSE or not _same(data, i):
                raise ValueError('it holds more than it says')
            about += [_words(i.comment), *map(_told, extra)]
        # nor may another archive stand before or after it
        if (items[0].header_offset if items else z.start_dir) or data[_listed(data, z, items):].strip(b'\0\n'):
            raise ValueError('it holds more than it says')
        files = [(name.decode(), _entry(data, i, room), i.is_dir()) for i, name in zip(items, names, strict=True)]
        return about + names, [(name, inner) for name, inner, folder in files if inner or not folder]


def _tar(data, room):
    about, files, end = [], [], 0
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as t:
        for i in t:
            if len(about) > 9 * MANY:
                raise ValueError('it holds too many files')
            if i.type not in tarfile.SUPPORTED_TYPES or i.issparse():
                raise ValueError('it holds a file of an unknown kind')
            # all that comes before it, and each word there by itself
            words = [x.encode() for x in (i.name, i.linkname, i.uname, i.gname)]        # an error where one is no UTF-8
            if max(map(len, words)) > LONG:             # one header can give them to all files that follow
                raise ValueError('it holds a name that is too long')
            about += [_told(data[end:i.offset_data]), *words]
            files += [(i.name, room.read(t.extractfile(i)))] if i.isreg() else []
            end = i.offset_data + (i.size if i.isreg() else 0)
            if data[end:t.offset].strip(b'\0'):         # what fills up the last block
                raise ValueError('it holds more than it says')
        if data[t.offset:].strip(b'\0'):                # it ends early, or another one follows
            raise ValueError('it holds more than it says')
    return about, files


def _head(data, at):
    """What gzip keeps before a file: its name, a comment, and what a program put there."""
    flags, end = data[at + 3], at + 10
    if flags & 4:
        end += 2 + struct.unpack_from('<H', data, end)[0]
    words = end
    for flag in (8, 16):
        end = data.index(b'\0', end) + 1 if flags & flag else end
    _words(data[words:end])
    return _told(data[at + 10:end])


def _alone(start):
    """A reader for a format that holds one file, in one piece or in several."""
    def read(data, room):
        about, out, at, many = [], [], 0, 0
        while at < len(data):
            about += [_head(data, at)] if data.startswith(b'\x1f\x8b\x08', at) else []
            packed, step, many = start(), 1024, many + 1
            while at < len(data) and not packed.eof:    # a step at a time, or each of many small parts would cost all that follows it
                out.append(packed.decompress(data[at:at + step], room.left + 1))
                room.take(len(out[-1]))
                at, step = min(at + step, len(data)), min(2 * step, 16 * STEP)
            if not packed.eof or many > MANY:
                raise ValueError('it is cut off, or holds too many parts')
            at = FILL.match(data, at - len(packed.unused_data)).end()
        return about, [('content', b''.join(out))]
    return read


KINDS = ((0, b'PK\3\4', _zip), (0, b'PK\5\6', _zip), (257, b'ustar', _tar), (0, b'\x1f\x8b', _alone(lambda: zlib.decompressobj(31))),
         (0, b'BZh', _alone(bz2.BZ2Decompressor)), (0, b'\xfd7zXZ\0', _alone(lzma.LZMADecompressor)))


def inside(data, room):
    """(what it says of its files as lines, the part of that which may be in another encoding, [(name, bytes) of each file]) for an
    archive, or None for what is none, or none that can be read to its end. Then nobody knows what else it holds."""
    for at, sign, read in KINDS:
        if room.left >= 0 and data.startswith(sign, at):
            try:
                about, files = read(data, room)
                return b'\n'.join(x for told in about for x in told.split(b'\0') if x), b'\0'.join([b'', *filter(STRANGE.search, about)]), files
            except (ValueError, OSError, EOFError, LookupError, OverflowError, RuntimeError, struct.error, zipfile.BadZipFile, tarfile.TarError, zlib.error, lzma.LZMAError):
                return None
    return None


def pieces(data, room):
    """The compressed pieces in other data, one after the other."""
    end, found, work = 0, [], 4 * len(data) + STEP
    for m in PIECE.finditer(data):
        if m.start() < end:
            continue
        if room.left <= 0 or work <= 0:
            break
        out, packed, at, step = [], zlib.decompressobj(), m.start(), 64
        try:
            while at < len(data) and not packed.eof and room.left > 0 and work > 0:
                work -= step                            # most of these are no piece, and there can be very many
                out.append(packed.decompress(data[at:at + step], room.left))
                room.left -= len(out[-1])
                at, step = at + step, min(2 * step, STEP)
        except zlib.error:
            continue
        end = min(at, len(data)) - len(packed.unused_data)
        found += [*out, b'\n']
    return b''.join(found)
