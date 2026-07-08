# Recommended permission allow-list (opt-in)

I did **not** write these into an active `settings.json` — widening the agent's own permissions is
something you should approve. Apply them yourself if you want fewer prompts for this project's
read-only inspection commands.

## How to apply
- Easiest: run `/permissions` in Claude Code and add the rules below, **or**
- Run the `/fewer-permission-prompts` skill (scans your transcript and proposes an allow-list), **or**
- Hand-edit `.claude/settings.json` (project) or `~/.claude/settings.json` (global) to include a
  `permissions.allow` array with these entries.

## Suggested rules (mostly inspection; review before adding)
```
Bash(otool:*)      Bash(file:*)       Bash(codesign:*)   Bash(lldb:*)
Bash(nm:*)         Bash(size:*)       Bash(strings:*)    Bash(dyld_info:*)
Bash(vtool:*)      Bash(dwarfdump:*)  Bash(spctl:*)      Bash(getconf:*)
Bash(pagesize:*)   Bash(sysctl:*)     Bash(sw_vers:*)    Bash(uname:*)
Bash(chmod:*)      Bash(stat:*)       Bash(od:*)         Bash(hexdump:*)
Bash(python3:*)    Bash(cp:*)         Bash(ls:*)
```

## Notes on scope
- `Bash(codesign:*)` and `Bash(chmod:*)` modify files — include them only if you're comfortable
  auto-approving signing and mode changes in this project.
- `Bash(python3:*)` is broad (Python can do anything). If you prefer tighter scope, use
  `Bash(python3 build_macho.py:*)` and `Bash(python3 inspect_sig.py:*)` instead — but the diagnostic
  `os.posix_spawn` heredocs (`python3 - <<…`) will then still prompt.
- Everything else is read-only inspection and safe to allow.
