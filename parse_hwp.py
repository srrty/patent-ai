import struct
import zlib
import sys

def parse_cfbf(filepath):
    with open(filepath, 'rb') as f:
        data = f.read()

    if data[:8] != b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
        print("Not a CFBF file")
        return {}

    sector_shift = struct.unpack('<H', data[30:32])[0]
    sector_size = 1 << sector_shift
    mini_shift = struct.unpack('<H', data[32:34])[0]
    mini_sector_size = 1 << mini_shift
    
    num_fat_sectors = struct.unpack('<I', data[44:48])[0]
    first_dir_sector = struct.unpack('<I', data[48:52])[0]
    first_minifat_sector = struct.unpack('<I', data[60:64])[0]
    num_minifat_sectors = struct.unpack('<I', data[64:68])[0]
    
    # Read FAT sector IDs from header (first 109)
    fat_sectors = []
    for i in range(min(num_fat_sectors, 109)):
        sec = struct.unpack('<I', data[76 + i*4 : 80 + i*4])[0]
        if sec < 0xFFFFFFFE:
            fat_sectors.append(sec)
            
    # Build FAT table
    fat = []
    for sec in fat_sectors:
        offset = 512 + sec * sector_size
        entries = struct.unpack(f'<{sector_size // 4}I', data[offset : offset + sector_size])
        fat.extend(entries)

    def get_chain(start_sec):
        chain = []
        curr = start_sec
        while curr < 0xFFFFFFFE and curr < len(fat):
            chain.append(curr)
            curr = fat[curr]
        return chain

    def read_stream(start_sec, size):
        chain = get_chain(start_sec)
        stream_data = b''.join(data[512 + s * sector_size : 512 + (s + 1) * sector_size] for s in chain)
        return stream_data[:size]

    # Read Directory Entries
    dir_chain = get_chain(first_dir_sector)
    dir_data = b''.join(data[512 + s * sector_size : 512 + (s + 1) * sector_size] for s in dir_chain)
    
    entries = {}
    for i in range(len(dir_data) // 128):
        entry_raw = dir_data[i*128 : (i+1)*128]
        name_len = struct.unpack('<H', entry_raw[64:66])[0]
        if name_len > 0:
            name = entry_raw[:name_len].decode('utf-16le', errors='ignore').rstrip('\x00')
            type_id = entry_raw[66]
            start_sec = struct.unpack('<I', entry_raw[116:120])[0]
            size = struct.unpack('<Q', entry_raw[120:128])[0]
            entries[name] = (type_id, start_sec, size)

    # MiniFAT handling
    root_start, root_size = entries.get('Root Entry', (0, 0, 0))[1:3]
    mini_stream = read_stream(root_start, root_size) if root_start < 0xFFFFFFFE else b''

    minifat = []
    if first_minifat_sector < 0xFFFFFFFE:
        minifat_chain = get_chain(first_minifat_sector)
        for s in minifat_chain:
            offset = 512 + s * sector_size
            minifat.extend(struct.unpack(f'<{sector_size // 4}I', data[offset : offset + sector_size]))

    def read_mini_stream(start_sec, size):
        chain = []
        curr = start_sec
        while curr < 0xFFFFFFFE and curr < len(minifat):
            chain.append(curr)
            curr = minifat[curr]
        stream_data = b''.join(mini_stream[s * mini_sector_size : (s + 1) * mini_sector_size] for s in chain)
        return stream_data[:size]

    streams = {}
    for name, (type_id, start_sec, size) in entries.items():
        if type_id == 2: # Stream
            if size < 4096 and mini_stream:
                streams[name] = read_mini_stream(start_sec, size)
            else:
                streams[name] = read_stream(start_sec, size)

    return streams

def extract_hwp_text(streams):
    text_pieces = []
    for name, stream_bytes in streams.items():
        if 'Section' in name or 'BodyText' in name:
            try:
                # Typically compressed with deflate raw (-15)
                decompressed = zlib.decompress(stream_bytes, -15)
            except Exception:
                try:
                    decompressed = zlib.decompress(stream_bytes)
                except Exception:
                    decompressed = stream_bytes
            
            # Parse HWP records
            offset = 0
            while offset + 4 <= len(decompressed):
                header = struct.unpack('<I', decompressed[offset:offset+4])[0]
                offset += 4
                tag_id = header & 0x3FF
                level = (header >> 10) & 0x3FF
                size = (header >> 20) & 0xFFF
                if size == 0xFFF:
                    size = struct.unpack('<I', decompressed[offset:offset+4])[0]
                    offset += 4
                
                payload = decompressed[offset : offset + size]
                offset += size
                
                # HWPTAG_PARA_TEXT = 67 (0x43)
                if tag_id == 67:
                    try:
                        # Filter out inline control characters
                        chars = []
                        p_off = 0
                        while p_off + 2 <= len(payload):
                            code = struct.unpack('<H', payload[p_off:p_off+2])[0]
                            p_off += 2
                            if code in (0, 1, 2, 3, 10, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23):
                                continue
                            elif code == 13: # carriage return / newline
                                chars.append('\n')
                            elif code in (4, 5, 6, 7, 8, 9, 19, 20):
                                p_off += 14 # skip control code parameters
                            else:
                                chars.append(chr(code))
                        para_text = ''.join(chars).strip()
                        if para_text:
                            text_pieces.append(para_text)
                    except Exception as e:
                        pass
    return text_pieces

if __name__ == '__main__':
    target = r"C:\Users\user\Downloads\[양식]_2026-2학기_졸업논문_1차_보고서(이름).hwp"
    streams = parse_cfbf(target)
    print("Streams found:", list(streams.keys()))
    texts = extract_hwp_text(streams)
    print("\n--- Extracted Text ---")
    for t in texts:
        print(t)
