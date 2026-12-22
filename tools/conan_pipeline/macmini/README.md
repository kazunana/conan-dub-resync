# Phase 2 — Mac mini (`192.168.3.6`) 零 AI 全自动批处理运维手册

> 遵循 `AGENTS.md §5`、`docs/01`、`docs/02` 全部硬约束：原生 Python 3.12 + ffmpeg + `BaiduPCS-Go`，**不安装 Antigravity、不调用任何 LLM API、无 Docker、严控 `≤ 5 GB` 瞬时盘占用、四步防丢盘清理闸门**。

## 1. 状态机架构

SQLite WAL 账本位于 `work/phase2/ledger.db`（支持断电/重启断点续跑 + 单实例进程锁 `work/phase2/engine.lock`）：

```text
pending -> downloaded -> shifted -> applied -> verified -> uploaded -> cleaned
                  \-> (truncated .m4a?) -> MKV单集抽音轨即删MKV
                  \-> (Tier C?) -> retry_or_review (自动重试阶梯 x3) -> needs_mbp
pending -> skipped_no_source (1029, 1038, 1042, 1061)
```

### 核心确定性能力（经 Phase 1 30 集全时代真机验证）
- **L1 间接对轴**：`A日 → B日` 同语言 12kHz Sushi；多集特辑自动粗定位切片拼缝；若遇传统 Sushi 链式漂移（如 `EP0200`）自动触发 `2.8s` 非链式独立窗 GCC-PHAT 救援。
- **L2 零回归精修（默认 `alg2`，无需 PyTorch）**：对直检偏差 `> 55 ms` 或漂移 `> 120 ms` 的集数，2.5 秒纯信号物理 DP 自动识别 `24fps → 23.976fps (atempo=1000/1001)` 与中场切点跳变，仅在实测误差严格降低 `≥ 25 ms` 且时长差 `≤ 0.5s` 时晋升，同步刷新台版字幕与中配弹幕。
- **坏源/缺集自动兜底**：`219–262`、`965–1067` 以及 `1–123` 中任何被检出 `< 10 MB` 或解码截断的 `.m4a`（如 `EP48/52/76/100`），自动降为**并发度 1** 拉取单个 MKV → 抽 `.m4a` 校验时长 → 可选回传云端复用 → `finally:` 立即删除 MKV。
- **四步防丢盘清理闸门**：`upload --norapid` → `ls -l` 逐文件大小与 MD5 核验 → 本地 `git commit` 偏移与进度快照 → **全部通过后才清理本批临时文件与本地大媒体**。

---

## 2. 首次部署（Mac mini 上执行）

```bash
# 1. 确认网盘登录态（严禁查看/打印任何凭证文件）
/opt/homebrew/bin/BaiduPCS-Go who && /opt/homebrew/bin/BaiduPCS-Go quota

# 2. 一键初始化 Python 3.12 .venv、安装依赖、预检并建账本
chmod +x tools/conan_pipeline/macmini/*.sh
./tools/conan_pipeline/macmini/setup_macmini.sh
```

> 默认不安装 PyTorch/Demucs（最省盘、最稳）。如需启用可选 `alg2_then_alg1` 终审，设置 `INSTALL_DEMUCS=1 ./tools/conan_pipeline/macmini/setup_macmini.sh`。

---

## 3. 日常启停与巡检命令

```bash
CLI=".venv/bin/conan-phase2"

# 查看实时进度面板（支持 --json）
"$CLI" status

# 先小批量试跑 1 批（推荐首次先加 --dry-run-upload 跑通，再去掉正式上传）
"$CLI" run --start 1 --end 10 --batch-size 5 --max-batches 1 --dry-run-upload

# 正式启动后台无人值守全集跑批（防休眠 + 日志轮转）
nohup ./tools/conan_pipeline/macmini/run_daemon.sh >/dev/null 2>&1 &

# 仅跑指定区间（例如先补齐 219-262 缺口区间，自动单集抽 MKV 后即删）
START_EP=219 END_EP=262 ./tools/conan_pipeline/macmini/run_daemon.sh

# 优雅停止（等当前单步写盘结束后退出，绝不破坏账本）
kill -TERM "$(cat work/phase2/engine.lock)"

# 将 needs_mbp 异常集重新入队重试
"$CLI" retry --eps 200
```

---

## 4. MBP 端异步排查闭环

Mac mini 每完成一批都会将最新报告上传至网盘 `/大工程 柯南/质量报告/`：
- `qa_summary.json` — 全集结构化质量指标
- `needs_review.md` — 仅列出 `Tier B` 与 `Tier C` 集号和原因
- `phase2_progress.json` — 状态机分布与 `needs_mbp` 队列

在 MacBook Pro 端拉取上述 3 个轻量文件后，可在 `Conan AV Sync Studio`（`tools/sync_inspector/start_studio.sh`）中针对异常集直连网盘画面排查，修复映射或参数后推回 Mac mini 继续跑批即可。
