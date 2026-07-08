---
name: macho-build-sign-run
description: Build, ad-hoc-sign, and run a hand-built arm64 Mach-O on Apple Silicon the way that actually works on macOS 26 (dyld + LC_MAIN + 16 KiB pages + LC_BUILD_VERSION). Use when asked to build/produce/compile-by-hand/sign/run a Mach-O exit binary or similar bare-metal executable in this project.
---

# Build → sign → run a hand-built arm64 Mach-O

Produce a runnable arm64 Mach-O with **no compiler/assembler/linker** — only `codesign`.

## The golden path
```bash
python3 build_macho.py OUT PAYLOAD dyld     # PAYLOAD = exit0 | exit42 | loop
chmod +x OUT                                # Python writes non-exec
codesign -s - OUT                            # the ONE external command (ad-hoc)
./OUT; echo $?                               # verify exit status
```
`dyld` is mandatory on macOS 26 (adds `LC_LOAD_DYLINKER` + `LC_MAIN`); a pure static
`LC_UNIXTHREAD` build is rejected with EBADEXEC. See `CLAUDE.md` §2 for why.

## Verify (all should pass)
```bash
file OUT                                     # -> Mach-O 64-bit executable arm64
codesign -dvv OUT                            # -> adhoc, CodeDirectory v=20400
codesign --verify --strict --verbose=2 OUT   # -> valid on disk
python3 inspect_sig.py OUT                    # CD v=0x20400, execSeg, page hashes MATCH
```

## Show the bytes
`python3 build_macho.py OUT exit0 dyld dump` prints the full annotated hex dump
(header / each load command / __text with the decoded instructions).

## Prove the code really runs
- `exit42` payload → `./OUT; echo $?` must print **42** (our `svc` set `x0`).
- `loop` payload → process stays alive (`./OUT & PID=$!; sleep 1; kill -0 $PID && kill -9 $PID`).

## If it fails
Get the exact reason (the shell hides it as `137`):
```python
import os
try:
    pid=os.posix_spawn("./OUT",["./OUT"],os.environ); _,st=os.waitpid(pid,0)
    print("rc", os.waitstatus_to_exitcode(st))
except OSError as e: print("errno", e.errno, os.strerror(e.errno))   # 85 = EBADEXEC
```
Then follow `.claude/skills/macho-diagnose` or hand off to the `macho-doctor` agent.
