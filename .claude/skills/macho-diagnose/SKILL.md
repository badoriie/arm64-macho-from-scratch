---
name: macho-diagnose
description: Figure out why a hand-built arm64 Mach-O is rejected or misbehaves on Apple Silicon — EBADEXEC, "Killed 9", errno 85, "Bad executable", codesign refusals, wrong exit code, cs_invalid_page. Use when a Mach-O won't load/run/sign and you need the exact root cause.
---

# Diagnose a broken arm64 Mach-O (macOS 26)

Run these in order and stop at the first mismatch.

## 1. Exact errno (not the shell's `137`)
```python
import os
try:
    pid=os.posix_spawn("./X",["./X"],os.environ); _,st=os.waitpid(pid,0)
    print("rc", os.waitstatus_to_exitcode(st))
except OSError as e: print("errno", e.errno, os.strerror(e.errno))
```
- `errno 85` (EBADEXEC) → kernel loader/signature reject (continue below).
- start-then-crash `SIGSEGV/SIGILL` → wrong entry pc or bad opcodes, not a loader issue.

## 2. Structure
```bash
otool -hv X          # magic, filetype=EXECUTE, flags; expect DYLDLINK/PIE for a dyld build
otool -l X           # ncmds/sizeofcmds, segnames, entry, LC_CODE_SIGNATURE dataoff/datasize
getconf PAGE_SIZE    # 16384 — every vmaddr/vmsize/fileoff must be 0x4000-aligned
```
Common structural faults: 4 KiB alignment instead of 16 KiB; **no `LC_LOAD_DYLINKER`+`LC_MAIN`**
(static → EBADEXEC); entry not inside `__TEXT`; `dataoff+datasize != filesize`.

## 3. Signature
```bash
python3 inspect_sig.py X
```
Require **CD v=0x20400**, `codeLimit == signature offset`, `execSegLimit == __TEXT filesize`,
`execSegFlags` has `CS_EXECSEG_MAIN_BINARY (0x1)`, and every code-page hash **MATCH**. If
`v=0x20100`/no execSeg → add `LC_BUILD_VERSION` (platform=macOS) and re-sign.

## 4. Isolate signature vs structure (control)
```bash
cp /usr/bin/true /tmp/t && codesign -f -s - /tmp/t && /tmp/t; echo $?
```
Runs → ad-hoc signing works on this box → your bug is **structural** (usually the dyld law).

## 5. Human-readable loader error
```bash
lldb --batch -o run -o quit -- ./X
```

## Root-cause table
| symptom | cause | fix |
|---|---|---|
| errno 85, perfect sig, static binary | no dyld | add `LC_LOAD_DYLINKER`+`LC_MAIN` (build flag `dyld`) |
| errno 85, offsets at 0x1000 | 4 KiB pages | re-align to 0x4000, pad file to 0x4000 |
| CD v=0x20100, no execSeg | missing build version | add `LC_BUILD_VERSION` |
| codesign "failed strict validation" | no `__LINKEDIT` segment | add empty `__LINKEDIT` |
| wrong `$?` | payload bug | fix the encoded `movz x0,#…` |

Do **not** rely on `log stream`/`log show` here (they return ~nothing), and there is no
`timeout(1)`. For deep cases, hand off to the `macho-doctor` agent.
