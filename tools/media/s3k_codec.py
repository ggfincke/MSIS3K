# tools/media/s3k_codec.py
# kosinski & kosinski moduled decoders for the sonic 3 disassembly's compressed art


# one kosinski stream from offset; returns the bytes and the offset just past the stream's end marker
def kosinski(data, offset=0):
    pos = offset
    descriptor = int.from_bytes(data[pos:pos + 2], 'little')
    pos += 2
    remaining = 16
    output = bytearray()

    def bit():
        nonlocal pos, descriptor, remaining
        result = descriptor & 1
        descriptor >>= 1
        remaining -= 1
        if remaining == 0:
            descriptor = int.from_bytes(data[pos:pos + 2], 'little')
            pos += 2
            remaining = 16
        return result

    while True:
        if bit():
            output.append(data[pos])
            pos += 1
            continue
        if bit():
            low, high = data[pos:pos + 2]
            pos += 2
            count = high & 7
            if count == 0:
                count = data[pos]
                pos += 1
                if count == 0:
                    break
                if count == 1:
                    continue
            else:
                count += 1
            back = ((high & 0xF8) << 5 | low) - 0x2000
        else:
            count = (bit() << 1 | bit()) + 1
            back = data[pos] - 0x100
            pos += 1
        for _ in range(count + 1):
            output.append(output[back])
    return bytes(output), pos


# a big-endian size word, then kosinski modules each padded to a 16-byte boundary. the output is what vram receives:
# Process_Kos_Module_Queue_Init sizes the dma from the header, reading $A000 as $8000, so a stream that decodes
# longer (the starpost stars' $C0 bytes under a $60 header) is cut to it
def moduled(data):
    expected = int.from_bytes(data[:2], 'big')
    if expected == 0xA000:
        expected = 0x8000
    pos = 2
    output = bytearray()
    while len(output) < expected:
        block, pos = kosinski(data, pos)
        output.extend(block)
        if len(output) < expected:
            pos = ((pos - 2 + 15) & ~15) + 2
    return bytes(output[:expected])
