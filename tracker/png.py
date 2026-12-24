"""표준 라이브러리만으로 PNG를 읽는다. 8비트, 비인터레이스만 지원."""
import struct
import zlib


def read_png(path):
    """(너비, 높이, 행 목록)을 돌려준다. 각 행은 RGBA 바이트(4 * 너비)."""
    with open(path, "rb") as f:
        data = f.read()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "PNG 아님"
    pos, idat, plte, trns = 8, [], None, None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
            assert depth == 8 and interlace == 0, (depth, interlace)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(b"".join(idat))
    stride = w * bpp
    rows, prev = [], bytearray(stride)
    p = 0
    for _ in range(h):
        f = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        prev = line
        rows.append(_rgba(line, w, ctype, plte, trns))
    return w, h, rows


def png_size(path):
    """PNG 머리(앞 24바이트)의 너비와 높이. 읽지 못하면 None."""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def _rgba(line, w, ctype, plte, trns):
    if ctype == 6:
        return bytes(line)
    out = bytearray(4 * w)
    if ctype == 2:
        out[0::4], out[1::4], out[2::4] = line[0::3], line[1::3], line[2::3]
        out[3::4] = b"\xff" * w
    elif ctype == 0:
        out[0::4] = out[1::4] = out[2::4] = line
        out[3::4] = b"\xff" * w
    elif ctype == 4:
        out[0::4] = out[1::4] = out[2::4] = line[0::2]
        out[3::4] = line[1::2]
    elif ctype == 3:
        for x, idx in enumerate(line):
            out[4 * x:4 * x + 3] = plte[3 * idx:3 * idx + 3]
            out[4 * x + 3] = trns[idx] if trns and idx < len(trns) else 255
    return bytes(out)


def encode_png(width, height, rows, level=-1):
    """RGBA 행 목록을 PNG 바이트로. level: zlib 압축 정도(1이 가장 빠름, -1은 보통)."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, level))
            + chunk(b"IEND", b""))


def write_png(path, width, height, rows):
    """RGBA 행 목록을 PNG로 쓴다. 확인용 이미지와 테스트에 쓴다."""
    with open(path, "wb") as f:
        f.write(encode_png(width, height, rows))
