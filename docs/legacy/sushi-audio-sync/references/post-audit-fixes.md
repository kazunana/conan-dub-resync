# Post-Audit Fixes (2026-07-17, commit bfea29a)

An external model audit caught 6 issues in sushi-bee v0.2.0, all fixed in one commit.

## Issues Found and Fixed

| Priority | Issue | Fix Applied |
|----------|-------|-------------|
| 🔴 P0 | `sushi.py` committed as symlink (git mode 120000) pointing to `/Volumes/仓鼠移动仓-/项目-柯南/工具/sushi_src/sushi.py` — dangling on any other machine | Replaced with real file (856 lines, mode 100755). `rm sushi.py && cp /real/path/sushi.py sushi.py && git add sushi.py` |
| 🔴 P1 | `tools/batch_shift.py:263` hardcoded `/Volumes/仓鼠移动仓-/项目-柯南` as default `base_dir` | Changed to `os.getcwd()` |
| 🟡 P2 | `demux.py:160` bare `except:` (upstream Python 2 code) | → `except Exception:` |
| 🟡 P2 | `wav.py:52` bare `except:` (upstream Python 2 code) | → `except Exception:` |
| 🟡 P2 | `setup.py.bak` stale residue from py2→py3 migration | `git rm setup.py.bak` |
| 🟡 P3 | `.gitignore` missing common entries | Added `.env`, `.idea/`, `.vscode/`, `*.local.*` |

## How to Check for the Symlink Trap

```bash
# Check if any file in git is a symlink (mode 120000)
git ls-tree -r HEAD | grep "^120000"

# If you see entries like:
# 120000 blob <hash>  sushi.py
# That's a symlink — the blob content is just the target path string

# Fix: replace with real file
rm <file> && cp /real/source <file> && git add <file>
```

## Audit Categories Worth Checking

1. **Git symlinks and hardcoded absolute paths** — `git ls-tree -r HEAD | grep 120000`, `grep -rn "/Volumes/\|/Users/\|/home/" --include="*.py"`
2. **Command injection surface** — `shell=True`, `os.system()`, `eval()`, `exec()`
3. **Bare except** — `grep -rn "^except:" --include="*.py"`
4. **Dependency version bounds** — `>=` without upper bound = compatibility risk
5. **.gitignore completeness** — `.env`, IDE dirs, `*.local.*`
6. **Stale files** — `*.bak`, `*.orig`, `__pycache__/` committed accidentally
7. **Commit message quality** — conventional commits, semantic scope

## Submodule Decision for Dead Upstream

tp7/sushi last commit: 2017-12-05 (9 years inactive). Submodule management
provides zero value for a frozen upstream — just commit source files directly.
Submodule overhead (`.gitmodules`, init/update, detached HEAD) is not justified.
