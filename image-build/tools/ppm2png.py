import sys, zlib, struct

def ppm_to_png(src, dst):
    with open(src, 'rb') as f:
        data = f.read()
    # parse P6 header
    idx = 0
    tokens = []
    while len(tokens) < 4:
        while data[idx:idx+1].isspace():
            idx += 1
        if data[idx:idx+1] == b'#':
            while data[idx:idx+1] != b'\n':
                idx += 1
            continue
        start = idx
        while not data[idx:idx+1].isspace():
            idx += 1
        tokens.append(data[start:idx])
    idx += 1
    assert tokens[0] == b'P6', tokens
    w, h, maxv = int(tokens[1]), int(tokens[2]), int(tokens[3])
    pix = data[idx:idx + w*h*3]
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw.extend(pix[y*w*3:(y+1)*w*3])
    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(bytes(raw), 6))
    png += chunk(b'IEND', b'')
    with open(dst, 'wb') as f:
        f.write(png)
    print(f"{w}x{h} -> {dst}")

if __name__ == '__main__':
    ppm_to_png(sys.argv[1], sys.argv[2])
