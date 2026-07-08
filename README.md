# arm64-macho-from-scratch

> A minimal, **valid, runnable** Mach-O executable for Apple Silicon — assembled **byte by byte in
> Python**, with **no compiler, assembler, or linker**. The only external tool used is `codesign`.

```console
$ python3 build_macho.py tiny_exit exit0 dyld
$ chmod +x tiny_exit
$ codesign -s - tiny_exit
$ ./tiny_exit; echo $?
0
```

That `0` is produced by three ARM64 instructions whose opcodes were derived by hand from the
encoding tables and written to disk as literal bytes — never assembled.

---

## Why this repo exists

"Hand-write a tiny Mach-O that just calls `exit(0)`" is a classic exercise. Every tutorial gives the
same recipe: `__PAGEZERO` + `__TEXT` + `LC_UNIXTHREAD`, pad to a 4 KB page, ad-hoc sign, done.

**On macOS 26 / Apple Silicon that recipe builds a perfectly-formed, correctly-signed binary that the
kernel flatly refuses to run** — `EBADEXEC` (errno 85), surfaced as `Killed: 9` from the shell and
"Bad executable (or shared library)" from `lldb`, with *no* code-signing log to explain it.

This repo contains the working build **and** the three fixes it took to get there, each found by
elimination. See [`CLAUDE.md`](CLAUDE.md) for the full engineering notes.

## The three things the tutorials don't tell you (macOS 26, Apple Silicon)

1. **It must be dynamically linked.** A pure-static `LC_UNIXTHREAD` `MH_EXECUTE` is rejected. You need
   `LC_LOAD_DYLINKER` → `/usr/lib/dyld` **and** `LC_MAIN`. *Minimal* dyld is enough — no `libSystem`,
   no dylibs, no fixups, no symbol table. dyld loads the dependency-free image and jumps to your
   entry; a raw `svc` exit never returns to it.
2. **Pages are 16 KiB, not 4 KiB.** `getconf PAGE_SIZE` → `16384`. Every segment `vmaddr`/`vmsize`/
   `fileoff` must be `0x4000`-aligned and the file padded to `0x4000`.
3. **You need `LC_BUILD_VERSION`.** Without it, `codesign` emits an old CodeDirectory (`v=0x20100`,
   no `execSeg`); the kernel wants `v=0x20400` with the executable-segment fields.

The signature was never the problem: ad-hoc `codesign -s -` works fine (re-signing `/usr/bin/true`
runs). The real gate is the **static-vs-dyld** requirement.

## The machine code

Three AArch64 instructions, each derived bit-by-bit and stored little-endian:

| assembly      | derivation                                   | word         | bytes on disk   |
|---------------|----------------------------------------------|--------------|-----------------|
| `mov x0, #0`  | `MOVZ`: `sf=1·opc=10·100101·hw=0·imm16=0·Rd=0` | `0xD2800000` | `00 00 80 d2`   |
| `mov x16, #1` | `MOVZ` base ` \| (1<<5) \| 16`                 | `0xD2800030` | `30 00 80 d2`   |
| `svc #0x80`   | `SVC` base `0xD4000001 \| (0x80<<5)`           | `0xD4001001` | `01 10 00 d4`   |

macOS arm64 syscall ABI: number in `x16`, args in `x0..x5`, trap with `svc #0x80`. Syscall `1` is
`exit`, so this is `exit(0)`.

## The Mach-O it builds

```
mach_header_64        MH_EXECUTE, arm64, flags: NOUNDEFS DYLDLINK TWOLEVEL PIE
LC_SEGMENT_64  __PAGEZERO     vmaddr 0            vmsize 0x100000000
LC_SEGMENT_64  __TEXT (r-x)   vmaddr 0x100000000  vmsize 0x4000   fileoff 0
   section    __text          addr   0x100000300  code @ file 0x300
LC_SEGMENT_64  __LINKEDIT     vmaddr 0x100004000  (codesign fills it)
LC_LOAD_DYLINKER   /usr/lib/dyld
LC_BUILD_VERSION   platform = macOS
LC_MAIN            entryoff = 0x300
LC_CODE_SIGNATURE  (added by codesign -s -)
```

Every field, offset and size is computed exactly by [`build_macho.py`](build_macho.py) and can be
dumped, annotated section-by-section:

```console
$ python3 build_macho.py tiny_exit exit0 dyld dump
```

## Quickstart

```bash
# build → sign → run
python3 build_macho.py tiny_exit exit0 dyld
chmod +x tiny_exit
codesign -s - tiny_exit
./tiny_exit; echo $?          # -> 0

# prove YOUR code runs (not just dyld exiting 0)
python3 build_macho.py t42 exit42 dyld && chmod +x t42 && codesign -s - t42
./t42; echo $?                # -> 42

# verify it's a real signed executable
file tiny_exit                # Mach-O 64-bit executable arm64
codesign -dvv tiny_exit       # adhoc, CodeDirectory v=20400
python3 inspect_sig.py tiny_exit   # parses the signature, checks page hashes
```

### See the failure for yourself

```bash
python3 build_macho.py demo exit0 && chmod +x demo && codesign -s - demo
./demo; echo $?               # -> 137  (SIGKILL: the static-binary rejection)
```

## `build_macho.py` options

```
python3 build_macho.py OUT [payload] [flags...]
  payload : exit0 (default) | exit42 | loop
  flags   : dyld         add LC_LOAD_DYLINKER + LC_MAIN   (required to run on macOS 26)
            pie          set MH_PIE
            no-linkedit  omit __LINKEDIT (codesign then refuses)
            no-buildver  omit LC_BUILD_VERSION (codesign emits an older CodeDirectory)
            presig       pre-create the LC_CODE_SIGNATURE slot
            fulldyld     also add LC_LOAD_DYLIB/symtab/etc.
            dump         print the full annotated hex dump
```

## Requirements

- **Apple Silicon (arm64)**, macOS — developed & verified on macOS 26.5 (Darwin 25), 16 KiB pages.
- **Python 3** (standard library only).
- **`codesign`** ships with macOS. `otool`/`lldb`/`nm` come with the Xcode Command Line Tools.
- Findings #1 (static/dyld) and #2 (page size) are version/arch-sensitive — re-verify on other
  macOS versions with the steps in [`CLAUDE.md`](CLAUDE.md).

## Repository layout

| path | what |
|------|------|
| `build_macho.py` | the byte-level builder (header, load commands, machine code, padding) |
| `inspect_sig.py` | parses the embedded code-signature SuperBlob / CodeDirectory and checks page hashes |
| `CLAUDE.md` | engineering notes: the three laws, the ARM64 cheat-sheet, the diagnostic playbook |
| `.claude/` | Claude Code helpers — `macho-doctor`/`arm64-asm` agents, build/diagnose skills, MCP notes |

## How it was debugged

Short version, since the kernel gives almost nothing to work with on this platform:

- The shell hides the real error as `137`; `os.posix_spawn` returns the true `errno 85` (`EBADEXEC`).
- `log stream` / `log show` produce nothing here, so the unified log is a dead end.
- Isolate *signature vs structure* by re-signing a known-good binary (`/usr/bin/true`) ad-hoc — it
  runs, proving `codesign` is fine and the fault is structural.
- From there it's elimination: alignment → signature version/execSeg → PIE → **dyld**.

Full playbook in [`CLAUDE.md`](CLAUDE.md) and `.claude/skills/macho-diagnose`.

---

*Built with, and documented for, [Claude Code](https://claude.com/claude-code).*
