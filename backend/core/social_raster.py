"""Read raster size from public upload headers without decoding user pixels."""
from struct import unpack


def _jpeg(stream):
    # Bound marker scans, including malformed APP/EXIF lengths.
    for _ in range(512):
        if stream.read(1) != b'\xff':
            break
        marker = stream.read(1)
        while marker == b'\xff' and stream.tell() < 1024 * 1024:
            marker = stream.read(1)
        if not marker or marker[0] in (0xDA, 0xD9, 0xFF):
            break
        size, = unpack('>H', stream.read(2))
        if size < 2:
            break
        if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3, 0xC9, 0xCA):
            _, height, width, count = unpack('>BHHB', stream.read(6))
            if count and size == 8 + count * 3 and len(stream.read(3 * count)) == 3 * count:
                return 'image/jpeg', width, height
            break
        stream.seek(size - 2, 1)
    raise ValueError('Missing JPEG frame')


def dimensions(stream, size):
    head = stream.read(32)
    if head.startswith(b'\xff\xd8'):
        stream.seek(-2, 2)
        if stream.read(2) == b'\xff\xd9':
            stream.seek(2)
            return _jpeg(stream)
    if head.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR') and size >= 45:
        stream.seek(-8, 2)
        if stream.read(8) == b'IEND\xaeB\x60\x82':
            return 'image/png', *unpack('>II', head[16:24])
    if head[:6] in (b'GIF87a', b'GIF89a') and size >= 14:
        stream.seek(-1, 2)
        if stream.read(1) == b';':
            return 'image/gif', *unpack('<HH', head[6:10])
    if (head[:4] == b'RIFF' and head[8:12] == b'WEBP' and size >= 30
            and int.from_bytes(head[4:8], 'little') + 8 == size):
        if head[12:16] == b'VP8X':
            return ('image/webp', int.from_bytes(head[24:27], 'little') + 1,
                    int.from_bytes(head[27:30], 'little') + 1)
        if head[12:16] == b'VP8L' and head[20] == 0x2F:
            packed = int.from_bytes(head[21:25], 'little')
            return 'image/webp', (packed & 16383) + 1, ((packed >> 14) & 16383) + 1
        if head[12:16] == b'VP8 ' and head[23:26] == b'\x9d\x01\x2a':
            width, height = unpack('<HH', head[26:30])
            return 'image/webp', width & 16383, height & 16383
    raise ValueError('Unsupported image header')
