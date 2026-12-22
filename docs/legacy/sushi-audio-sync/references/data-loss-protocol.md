# Data Loss Incident and Product Backup Protocol

## Incident (2026-07-17)

822 shift files + 780 B日 ASS subtitles + 1195-entry mapping table — all
stored exclusively on a mobile hard drive (`/Volumes/仓鼠移动仓-/`). The drive
was lost. Zero backup existed in any git repo. All computed products were
destroyed. The sushi-bee tool code survived because it was in `~/Projects/`
and pushed to Gitea.

## Root Cause

Computed products (shift files, generated ASS, mapping table) were written
to the mobile hard drive's `偏移值/` and `B日/` directories. No `git init`,
no `git add`, no `git push` was ever run on these directories. The tool code
(sushi-bee) was in a separate repo (`~/Projects/sushi-bee/`) and was safe.

## The Rule

**Computed products must be committed to a git repo immediately after
generation.** No exceptions. "I'll push it later" = data loss.

### Protocol

1. **Before starting batch computation**, create a git repo in the output directory:
   ```bash
   cd /path/to/偏移值/
   git init
   git remote add origin https://your-git-host.example.com/user/conan-data.git
   ```

2. **During batch computation**, commit every N episodes (e.g. every 10):
   ```python
   # In batch_shift.py, after each successful episode:
   if count % 10 == 0:
       subprocess.run(["git", "add", "."], cwd=shift_dir)
       subprocess.run(["git", "commit", "-m", f"batch: EP{start}-EP{end}"], cwd=shift_dir)
       subprocess.run(["git", "push"], cwd=shift_dir)
   ```

3. **After batch completion**, commit and push everything:
   ```bash
   cd /path/to/project
   git add 偏移值/ 映射表/ B日/*.ass
   git commit -m "data: N集偏移值+字幕+映射表"
   git push
   ```

4. **Verify backup**:
   ```bash
   git log --oneline | head -5
   git status  # should be clean
   ls 偏移值/EP*_shift.txt | wc -l  # verify count
   ```

### Why mobile drives are not backup

A mobile/external hard drive is "transportable storage", not "backup".
Backup = 3-2-1 rule: 3 copies, 2 media types, 1 offsite.

### Separation of concerns

| Data type | Where it should live | Why |
|-----------|---------------------|-----|
| Source audio (mp3/m4a) | External drive OK | Large, irreproducible, but not your work product |
| Source ASS subtitles | External drive + git | Need to reproduce, but stable |
| Computed shift files | **Git repo (local + remote)** | Your work product. Must survive disk loss. |
| Generated B日 ASS | **Git repo (local + remote)** | Your work product. Must survive disk loss. |
| Mapping table | **Git repo (local + remote)** | Small, critical, irreplaceable |
| Tool code (sushi-bee) | Git repo | Already handled correctly |

## Recovery plan

When data is lost:
1. Tool code is safe in Gitea → `git clone`
2. Recover source audio (re-download or re-find)
3. Rebuild mapping table from A日/B日 filenames
4. Re-run batch_shift.py (5-way parallel, ~75 min for 822 episodes)
5. Re-run batch apply (~30s for 683 episodes)
6. **This time: commit and push after each batch**

## Cost of data loss

- 822 shift files: 75 minutes compute time (5-way parallel)
- 780 B日 ASS: 30 seconds apply time
- Mapping table: 1 hour manual extraction from 萌娘百科
- Source audio: hours to re-download
- Total recovery: ~3-4 hours if source audio is available
- If source audio is also lost: days/weeks
