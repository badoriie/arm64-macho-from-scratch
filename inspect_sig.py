#!/usr/bin/env python3
# Parse the embedded code-signature SuperBlob / CodeDirectory of a Mach-O.
import struct, sys, hashlib

path = sys.argv[1]
data = open(path, "rb").read()

# --- locate LC_CODE_SIGNATURE ---
magic, = struct.unpack_from("<I", data, 0)
assert magic == 0xFEEDFACF
ncmds, = struct.unpack_from("<I", data, 16)
off = 32
sig_off = sig_size = None
for _ in range(ncmds):
    cmd, cmdsize = struct.unpack_from("<II", data, off)
    if cmd == 0x1D:  # LC_CODE_SIGNATURE
        sig_off, sig_size = struct.unpack_from("<II", data, off + 8)
    off += cmdsize
print(f"file size            = {len(data)} (0x{len(data):x})")
print(f"LC_CODE_SIGNATURE    = off {sig_off} (0x{sig_off:x}), size {sig_size} (0x{sig_size:x})")

# --- SuperBlob (big-endian!) ---
sb_magic, sb_len, sb_count = struct.unpack_from(">III", data, sig_off)
print(f"SuperBlob magic=0x{sb_magic:08x} len={sb_len} count={sb_count}")
for i in range(sb_count):
    typ, o = struct.unpack_from(">II", data, sig_off + 12 + i*8)
    bmagic, blen = struct.unpack_from(">II", data, sig_off + o)
    print(f"  blob[{i}] type=0x{typ:08x} @+{o} magic=0x{bmagic:08x} len={blen}")

# --- CodeDirectory (find the 0xfade0c02 blob) ---
for i in range(sb_count):
    typ, o = struct.unpack_from(">II", data, sig_off + 12 + i*8)
    base = sig_off + o
    bmagic, blen = struct.unpack_from(">II", data, base)
    if bmagic == 0xFADE0C02:
        (cd_magic, cd_len, version, flags, hashOffset, identOffset,
         nSpecialSlots, nCodeSlots, codeLimit, hashSize, hashType,
         platform, pageSize, spare2) = struct.unpack_from(">IIIIIIIIIBBBBI", data, base)
        print("\n--- CodeDirectory ---")
        print(f"  version     = 0x{version:x}")
        print(f"  flags       = 0x{flags:x}")
        print(f"  codeLimit   = {codeLimit} (0x{codeLimit:x})")
        print(f"  hashSize    = {hashSize}  hashType={hashType}  pageSize=2^{pageSize}={1<<pageSize}")
        print(f"  nSpecialSlots = {nSpecialSlots}   nCodeSlots = {nCodeSlots}")
        ident = data[base+identOffset:data.index(b'\x00', base+identOffset)].decode()
        print(f"  identifier  = {ident!r}")
        if version >= 0x20400:
            # CD fixed header: 44 bytes + scatter(4)+team(4)+spare3(4)+codeLimit64(8) = 64, then execSeg
            execSegBase, execSegLimit, execSegFlags = struct.unpack_from(">QQQ", data, base+64)
            print(f"  execSegBase =0x{execSegBase:x} execSegLimit=0x{execSegLimit:x} execSegFlags=0x{execSegFlags:x}")
        else:
            print(f"  execSeg     = (absent; CD version < 0x20400)")
        # verify each code page hash against the actual file content
        ps = 1 << pageSize
        print("  code-page hash check (embedded vs recomputed sha256 of mapped file pages):")
        ok_all = True
        for s in range(nCodeSlots):
            emb = data[base+hashOffset + s*hashSize : base+hashOffset + (s+1)*hashSize]
            start = s*ps
            end = min(start+ps, codeLimit)
            calc = hashlib.sha256(data[start:end]).digest()
            ok = (emb == calc)
            ok_all &= ok
            print(f"    page {s}: file[0x{start:x}:0x{end:x}]  {'MATCH' if ok else 'MISMATCH'}")
            if not ok:
                print(f"       embedded  = {emb.hex()}")
                print(f"       recomputed= {calc.hex()}")
        print(f"  ALL PAGE HASHES {'OK' if ok_all else 'FAILED'}")
