# CLAUDE.md — Hand-built Mach-O for Apple Silicon

Project: construct **valid, runnable arm64 Mach-O binaries entirely by hand** (every byte via
`struct.pack`), with **no compiler / assembler / linker**. The only external tool permitted for
producing a runnable artifact is `codesign` (ad-hoc). This file encodes the hard-won facts so we
don't re-derive them each session.

Environment: Apple Silicon (arm64), macOS 26.x (Darwin 25), 16 KiB hardware pages, Python 3.

---

## 0. Hard rules (do not break)

- **No `clang`/`gcc`/`as`/`ld`/`nasm`/any assembler or build tool** to produce machine code. Derive
  ARM64 opcodes by hand and write them as literal little-endian bytes.
- **`codesign` is the only external command** that touches the artifact: `codesign -s - <path>`.
- Inspection tools (`otool`, `file`, `codesign -dvv`, `lldb`, `nm`, `size`, `dyld_info`) are fine
  **after** the fact — never to *generate* bytes.
- `xxd`/`printf`-to-bytes tricks that assemble opcodes from mnemonics are **not** allowed for
  construction (inspection is fine).

## 1. The golden path (this actually runs on macOS 26)

```bash
python3 build_macho.py tiny_exit exit0 dyld   # build the raw bytes
chmod +x tiny_exit                            # Python writes non-exec; set the bit
codesign -s - tiny_exit                        # the ONE external command (ad-hoc)
./tiny_exit; echo $?                           # -> 0
```

Working load-command layout (`MH_EXECUTE`, flags `NOUNDEFS DYLDLINK TWOLEVEL PIE`):

```
__PAGEZERO            vmaddr 0            vmsize 0x100000000
__TEXT   (r-x)        vmaddr 0x100000000 vmsize 0x4000  fileoff 0      filesize 0x4000
  __text  section     addr   0x100000300 size   code    offset 0x300
__LINKEDIT (r--)      vmaddr 0x100004000                fileoff 0x4000 (codesign fills)
LC_LOAD_DYLINKER      /usr/lib/dyld
LC_BUILD_VERSION      platform = macOS
LC_MAIN               entryoff = 0x300
LC_CODE_SIGNATURE     (added by codesign)
```

## 2. THE THREE LAWS OF macOS-26 arm64 exec (why the "obvious" recipe fails)

A structurally perfect, correctly-signed **static** binary is refused at `exec` with **EBADEXEC
(errno 85)** — surfaced as SIGKILL/`137` from zsh, `errno 85` from `os.posix_spawn`, and
`"Bad executable (or shared library)"` from lldb. There is **no AMFI log** because the rejection is
in the kernel Mach-O loader (`load_machfile`), not code-signing. The fixes:

1. **Must be dyld-linked.** Pure-static `LC_UNIXTHREAD` `MH_EXECUTE` is rejected. Use
   `LC_LOAD_DYLINKER` → `/usr/lib/dyld` **+** `LC_MAIN`. Minimal dyld is enough — **no** `LC_LOAD_DYLIB`,
   libSystem, fixups, or symtab. dyld loads the dependency-free image and jumps to `LC_MAIN`; a raw
   `svc` entry (`mov x0,#0; mov x16,#1; svc #0x80`) exits directly and never returns to dyld.
2. **16 KiB pages, not 4 KiB.** `getconf PAGE_SIZE` = 16384. Segment vmaddr/vmsize/fileoff must be
   0x4000-aligned; pad the file to 0x4000. The classic "one page = 4096" guidance is wrong here.
3. **`LC_BUILD_VERSION` (platform=macOS) is required** for `codesign` to emit a CodeDirectory
   **v=0x20400 with execSeg** (execSegBase/Limit/Flags = `CS_EXECSEG_MAIN_BINARY`). Without it you
   get the old v=0x20100 (no execSeg).

The signature was never the blocker: ad-hoc `codesign -s -` works (re-signing `/usr/bin/true` runs).
codesign over-reserving `datasize` (~18304 for a fresh add vs ~235 used) is harmless. PIE alone does
not fix it — the dyld requirement is the real gate.

## 3. Environment quirks (tool behaviour on this box)

- **No `timeout(1)`** on macOS. To bound a run: `./x & PID=$!; sleep N; kill -0 $PID && kill -9 $PID`.
- **`log stream` / `log show` return ~nothing here** — do not rely on the unified log for exec/AMFI
  failures. Use the tools below instead.
- **Get the exact rejection reason with Python**, not the shell (the shell hides errno as `137`):
  ```python
  import os
  try:
      pid=os.posix_spawn("./x",["./x"],os.environ); _,st=os.waitpid(pid,0)
      print("rc",os.waitstatus_to_exitcode(st))
  except OSError as e:
      print("errno",e.errno,os.strerror(e.errno))   # 85 == EBADEXEC (loader reject)
  ```
- `lldb --batch -o run -o quit -- ./x` gives a human-readable load error.
- Python writes files without the exec bit — always `chmod +x` before running.

## 4. ARM64 encoding cheat-sheet (derive, then verify)

All words are 32-bit, stored **little-endian**. Verified encodings:

| instruction        | 32-bit word  | on-disk bytes  | how it's built |
|--------------------|--------------|----------------|----------------|
| `mov x0, #0`       | `0xD2800000` | `00 00 80 d2`  | MOVZ: `1·10·100101·hw=00·imm16·Rd` |
| `mov x16, #1`      | `0xD2800030` | `30 00 80 d2`  | `0xD2800000 \| (imm16<<5) \| Rd` |
| `mov x16, #N`      | `0xD2800000 \| (N<<5) \| 16` | — | MOVZ Rd=16 |
| `svc #0x80`        | `0xD4001001` | `01 10 00 d4`  | `0xD4000001 \| (0x80<<5)` |
| `ret`              | `0xD65F03C0` | `c0 03 5f d6`  | RET (branch to x30) |
| `nop`              | `0xD503201F` | `1f 20 03 d5`  | |
| `b .` (spin)       | `0x14000000` | `00 00 00 14`  | B, imm26=0 |

**macOS arm64 syscall ABI:** number in `x16`, args in `x0..x5`, trap with `svc #0x80`; return in
`x0` (carry flag set on error). BSD numbers: `exit`=1, `read`=3, `write`=4, `open`=5, `close`=6.

## 5. File map

- `build_macho.py OUT [payload] [flags…]` — the byte-level builder.
  - payload: `exit0` (default) · `exit42` (proves our code sets `$?`) · `loop` (spin, proves on-CPU)
  - flags: `dyld` (LC_LOAD_DYLINKER+LC_MAIN — **use this**) · `pie` · `no-linkedit` · `presig` ·
    `fulldyld` · `no-buildver` · `dump` (print full annotated hex dump)
- `inspect_sig.py <binary>` — parse the embedded code-signature SuperBlob / CodeDirectory, print
  version/codeLimit/pageSize/execSeg and **verify each code-page hash** against the file.

## 6. Diagnostic playbook (binary won't run)

1. `python3 - <<'PY' … os.posix_spawn …` → get the errno. `85` = loader reject (structural/dyld);
   a real crash after start = wrong pc/code (SIGSEGV 11 / SIGILL 4), not 85.
2. `otool -hv <bin>` and `otool -l <bin>` → sanity-check header flags, ncmds/sizeofcmds, segment
   alignment (must be 0x4000), entry (`LC_MAIN entryoff` / `LC_UNIXTHREAD pc`).
3. `getconf PAGE_SIZE` → confirm 16384; re-check every vmaddr/vmsize/fileoff is 0x4000-aligned.
4. `python3 inspect_sig.py <bin>` → CD must be **v=0x20400**, execSeg limit = __TEXT size, all page
   hashes MATCH. If v=0x20100 → add `LC_BUILD_VERSION`.
5. Control: `cp /usr/bin/true /tmp/t && codesign -f -s - /tmp/t && /tmp/t; echo $?` → proves ad-hoc
   signing itself is fine on this machine (isolates signature vs structure).
6. Still 85 with a perfect signature ⇒ **structural** ⇒ it's the static/dyld law (#2.1).

## 7. Permissions & MCP

- **Permissions:** to stop re-approving the inspection commands, apply the allow-list in
  `.claude/RECOMMENDED-PERMISSIONS.md` (via `/permissions` or the `/fewer-permission-prompts` skill).
  It is *not* auto-activated — widening the agent's own permissions is left for you to approve.
- **MCP:** this bare-metal workflow needs **no MCP server** — the built-in Bash/Read/Write/Edit
  tools plus `codesign`/`otool`/`lldb`/`nm`/`dyld_info` cover everything, so `.mcp.json` ships empty.
  Ready-to-copy optional servers (fetch/filesystem) are in `.claude/mcp-examples.md`.

## 8. Agents & skills in this repo

- Agent `macho-doctor` — diagnose/fix why a hand-built Mach-O won't load/run/sign (EBADEXEC, etc.).
- Agent `arm64-asm` — hand-encode/decode AArch64 instructions (no assembler).
- Skill `macho-build-sign-run` — the build → `codesign -s -` → verify → run loop.
- Skill `macho-diagnose` — the ordered root-cause playbook for a broken binary.
