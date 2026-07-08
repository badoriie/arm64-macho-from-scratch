#!/usr/bin/env python3
# ---------------------------------------------------------------------------
# Hand-built minimal Mach-O arm64 executable.  NO assembler / compiler / linker.
# Every byte is derived and written explicitly with struct.pack.
#
# usage: build_macho.py OUT [payload] [flags...]
#   payload : exit0 (default) | exit42 | loop
#   flags   : no-linkedit   -> omit hand-made __LINKEDIT (let codesign add it)
#             presig        -> pre-create LC_CODE_SIGNATURE + sized __LINKEDIT
# ---------------------------------------------------------------------------
import struct, sys

argv     = sys.argv[1:]
OUT      = argv[0] if argv else "tiny_exit"
payload  = argv[1] if len(argv) > 1 and not argv[1].startswith("-") and argv[1] in ("exit0","exit42","loop") else "exit0"
flags    = set(a.lstrip("-") for a in argv)
WITH_LINKEDIT = "no-linkedit" not in flags
WITH_SIG      = "presig" in flags
if WITH_SIG:
    WITH_LINKEDIT = True

# =====================  Mach-O / ARM constants  ============================
MH_MAGIC_64           = 0xFEEDFACF
CPU_TYPE_ARM64        = 0x0100000C      # CPU_ARCH_ABI64 | CPU_TYPE_ARM(12)
CPU_SUBTYPE_ARM64_ALL = 0x00000000
MH_EXECUTE            = 0x2
MH_NOUNDEFS           = 0x1

LC_SEGMENT_64         = 0x19
LC_UNIXTHREAD         = 0x05
LC_CODE_SIGNATURE     = 0x1D

ARM_THREAD_STATE64        = 6
ARM_THREAD_STATE64_COUNT  = 68          # sizeof(arm_thread_state64_t)/4 = 272/4

VM_PROT_READ    = 0x1
VM_PROT_EXECUTE = 0x4

PAGE        = 0x4000                     # Apple Silicon HW page = 16 KiB (NOT 4 KiB!)
TEXT_VMBASE = 0x100000000               # __TEXT vmaddr (after 4 GiB __PAGEZERO)

# =====================  ARM64 machine code (hand-encoded)  ==================
if payload == "loop":
    INSNS = [("b .   (spin)", 0x14000000)]                       # B group, imm26=0
elif payload == "exit42":
    INSNS = [("mov  x0,  #42", 0xD2800540),                      # MOVZ X0,#42
             ("mov  x16, #1",  0xD2800030),                      # MOVZ X16,#1
             ("svc  #0x80",    0xD4001001)]                      # SVC  #0x80
else:  # exit0
    INSNS = [("mov  x0,  #0",  0xD2800000),                      # MOVZ X0,#0
             ("mov  x16, #1",  0xD2800030),                      # MOVZ X16,#1
             ("svc  #0x80",    0xD4001001)]                      # SVC  #0x80
text_bytes = b"".join(struct.pack("<I", w) for _, w in INSNS)

# =====================  helpers  ===========================================
def pad16(name):
    b = name.encode(); assert len(b) <= 16
    return b + b"\x00" * (16 - len(b))

SEG_CMD_SIZE = 72
SEC_SIZE     = 80
UT_CMD_SIZE  = 16 + ARM_THREAD_STATE64_COUNT * 4     # 288
SIG_CMD_SIZE = 16
BV_CMD_SIZE  = 24                                     # LC_BUILD_VERSION, ntools=0
LC_BUILD_VERSION = 0x32
PLATFORM_MACOS   = 1
LC_LOAD_DYLINKER = 0x0E
LC_MAIN          = 0x80000028
LC_DYLD_CHAINED_FIXUPS = 0x80000034
LC_DYLD_EXPORTS_TRIE   = 0x80000033
LC_LOAD_DYLIB    = 0x0C
LC_SYMTAB        = 0x02
LC_DYSYMTAB      = 0x0B
DYLD_PATH   = b"/usr/lib/dyld\x00"
DYLINKER_CMD_SIZE = (12 + len(DYLD_PATH) + 7) & ~7          # pad to 8
MAIN_CMD_SIZE     = 24
LIBSYS_PATH = b"/usr/lib/libSystem.B.dylib\x00"
DYLIB_CMD_SIZE    = (24 + len(LIBSYS_PATH) + 7) & ~7
FIXUPS_CMD_SIZE   = 16                                       # linkedit_data_command
SYMTAB_CMD_SIZE   = 24
DYSYMTAB_CMD_SIZE = 80

WITH_BUILDVER = "no-buildver" not in flags
USE_DYLD      = "dyld" in flags

# ---- size pass: how big are the load commands (independent of field values) ----
lc_sizes  = [SEG_CMD_SIZE]                       # __PAGEZERO
lc_sizes += [SEG_CMD_SIZE + SEC_SIZE]            # __TEXT + __text
if WITH_LINKEDIT:
    lc_sizes += [SEG_CMD_SIZE]                   # __LINKEDIT
FULL_DYLD = "fulldyld" in flags
if USE_DYLD:
    lc_sizes += [DYLINKER_CMD_SIZE]
    if FULL_DYLD:
        lc_sizes += [FIXUPS_CMD_SIZE, DYLIB_CMD_SIZE, SYMTAB_CMD_SIZE, DYSYMTAB_CMD_SIZE]
if WITH_BUILDVER:
    lc_sizes += [BV_CMD_SIZE]                    # LC_BUILD_VERSION
lc_sizes += [MAIN_CMD_SIZE] if USE_DYLD else [UT_CMD_SIZE]   # LC_MAIN | LC_UNIXTHREAD
if WITH_SIG:
    lc_sizes += [SIG_CMD_SIZE]                   # LC_CODE_SIGNATURE
ncmds      = len(lc_sizes)
sizeofcmds = sum(lc_sizes)
lc_end     = 32 + sizeofcmds

CODE_OFF   = 0x300                       # header slack (lc_end..CODE_OFF) for codesign
assert CODE_OFF >= lc_end + 16, (hex(CODE_OFF), hex(lc_end))
TEXT_ADDR  = TEXT_VMBASE + CODE_OFF
ENTRY_PC   = TEXT_ADDR
LINKEDIT_OFF  = PAGE
SIG_RESERVE   = 0x2000 if WITH_SIG else 0            # space reserved for signature

# =====================  build load commands  ===============================
def seg(name, vmaddr, vmsize, fileoff, filesize, maxp, initp, nsects, extra=b""):
    return struct.pack("<II16sQQQQiiII",
        LC_SEGMENT_64, SEG_CMD_SIZE + len(extra), pad16(name),
        vmaddr, vmsize, fileoff, filesize, maxp, initp, nsects, 0) + extra

S_ATTR_PURE_INSTRUCTIONS = 0x80000000
S_ATTR_SOME_INSTRUCTIONS = 0x00000400
sec_text = struct.pack("<16s16sQQIIIIIIII",
    pad16("__text"), pad16("__TEXT"),
    TEXT_ADDR, len(text_bytes), CODE_OFF, 2, 0, 0,
    S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS, 0, 0, 0)

lcs, labels = [], []
def add(label, blob):
    labels.append((label, 32 + sum(len(b) for b in lcs), len(blob)))
    lcs.append(blob)

add("LC_SEGMENT_64  __PAGEZERO", seg("__PAGEZERO", 0x0, TEXT_VMBASE, 0x0, 0x0, 0, 0, 0))
add("LC_SEGMENT_64  __TEXT (+ __text section)",
    seg("__TEXT", TEXT_VMBASE, PAGE, 0x0, PAGE,
        VM_PROT_READ | VM_PROT_EXECUTE, VM_PROT_READ | VM_PROT_EXECUTE, 1, sec_text))
if WITH_LINKEDIT:
    le_filesize = SIG_RESERVE if WITH_SIG else 0x0
    add("LC_SEGMENT_64  __LINKEDIT",
        seg("__LINKEDIT", TEXT_VMBASE + PAGE, PAGE, LINKEDIT_OFF, le_filesize,
            VM_PROT_READ, VM_PROT_READ, 0))
if USE_DYLD:
    dyl = struct.pack("<III", LC_LOAD_DYLINKER, DYLINKER_CMD_SIZE, 12) + DYLD_PATH
    add("LC_LOAD_DYLINKER  /usr/lib/dyld", dyl + b"\x00" * (DYLINKER_CMD_SIZE - len(dyl)))
if WITH_BUILDVER:
    add("LC_BUILD_VERSION  (platform=macOS)",
        struct.pack("<IIIIII", LC_BUILD_VERSION, BV_CMD_SIZE, PLATFORM_MACOS, 0x000E0000, 0x000E0000, 0))
if USE_DYLD:
    add("LC_MAIN  entryoff=0x%x" % CODE_OFF, struct.pack("<IIQQ", LC_MAIN, MAIN_CMD_SIZE, CODE_OFF, 0))
else:
    add("LC_UNIXTHREAD  (ARM_THREAD_STATE64, pc=entry)",
        struct.pack("<IIII", LC_UNIXTHREAD, UT_CMD_SIZE, ARM_THREAD_STATE64, ARM_THREAD_STATE64_COUNT)
        + struct.pack("<29Q", *([0]*29)) + struct.pack("<QQQQ", 0, 0, 0, ENTRY_PC) + struct.pack("<II", 0, 0))
if WITH_SIG:
    add("LC_CODE_SIGNATURE", struct.pack("<IIII", LC_CODE_SIGNATURE, SIG_CMD_SIZE, LINKEDIT_OFF, SIG_RESERVE))

loadcmds = b"".join(lcs)
assert len(loadcmds) == sizeofcmds, (len(loadcmds), sizeofcmds)

# =====================  header + file image  ===============================
MH_PIE = 0x200000
MH_DYLDLINK = 0x4
MH_TWOLEVEL = 0x80
hdr_flags = MH_NOUNDEFS | (MH_PIE if ("pie" in flags or USE_DYLD) else 0)
if USE_DYLD:
    hdr_flags |= MH_DYLDLINK | MH_TWOLEVEL
header = struct.pack("<IIIIIIII",
    MH_MAGIC_64, CPU_TYPE_ARM64, CPU_SUBTYPE_ARM64_ALL, MH_EXECUTE,
    ncmds, sizeofcmds, hdr_flags, 0)

filelen = PAGE + (SIG_RESERVE if WITH_SIG else 0)
img = bytearray(filelen)
img[0:32]                = header
img[32:32+len(loadcmds)] = loadcmds
img[CODE_OFF:CODE_OFF+len(text_bytes)] = text_bytes

with open(OUT, "wb") as f:
    f.write(img)

# =====================  annotated hex dump  ================================
def dump(label, start, length):
    print(f"\n== {label}   [file 0x{start:04x}..0x{start+length:04x}, {length} B]")
    for off in range(start, start+length, 16):
        chunk = img[off:min(off+16, start+length)]
        print(f"   0x{off:04x}:  " + " ".join(f"{b:02x}" for b in chunk))

if "dump" in flags:
    print(f"\n#### {OUT}: {len(img)} bytes | payload={payload} | ncmds={ncmds} "
          f"sizeofcmds={sizeofcmds}(0x{sizeofcmds:x}) | entry(file off)=0x{CODE_OFF:x} "
          f"entry(vm)=0x{ENTRY_PC:x} | flags=0x{hdr_flags:x}")
    dump("mach_header_64", 0, 32)
    for lbl, off, ln in labels:
        dump(lbl, off, ln)
    dump("__text  (hand-encoded ARM64 machine code)", CODE_OFF, len(text_bytes))
    print("\n== instruction decode (little-endian words on disk) ==")
    for (mnem, word), off in zip(INSNS, range(CODE_OFF, CODE_OFF + 4*len(INSNS), 4)):
        le = struct.pack("<I", word)
        print(f"   0x{off:04x}:  {' '.join(f'{b:02x}' for b in le)}   =0x{word:08x}   {mnem}")
    print(f"\n   (bytes 0x{CODE_OFF+len(text_bytes):x}..0x{PAGE:x} are zero padding to fill the 16 KiB page)")
else:
    print(f"built {OUT}: {len(img)} bytes | payload={payload} | use_dyld={USE_DYLD} "
          f"with_linkedit={WITH_LINKEDIT} | ncmds={ncmds} sizeofcmds={sizeofcmds}(0x{sizeofcmds:x}) "
          f"lc_end=0x{lc_end:x} entry=0x{ENTRY_PC:x} flags=0x{hdr_flags:x}")
