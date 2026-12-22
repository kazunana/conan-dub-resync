# AGENTS.md — 柯南台配・字幕・弹幕网飞对齐工程宪法

> 本文件是 `/Users/dingyi/柯南` 仓库所有 AI Agent（Antigravity / Codex / Claude Code）与人类协作者的**最高约束规范**。修改代码、运行批处理、上传/清理云端或本地文件前，必须遵守本文件全部规则。

## 1. 项目使命与核心产出

将老版 / 海外版（B站源）的 **台配国语音轨**、**台版字幕（OCR ASS / SRT）** 以及 **弹幕文件（ASS）**，全部精确适配对齐到 **现代网飞重制版 1080p 高画质画面（NetflixJP 时间轴）** 上。

最终三件套轻量化成品（按 `B日` 网飞集号命名）：
- **国语音轨**（`B台` 音频成品，`.m4a` AAC 或 `.mp3`）
- **台版字幕**（对齐并补全校对后的 `.ass` / `.srt`）
- **同轴弹幕**（对齐后的 B站 `.ass` 弹幕）
- **附带产物**：分段偏移表 `EP{B}_shift.txt` 与质量报告 `qa_summary.json` / `needs_review.md`

---

## 2. 标准术语与 A/B 命名规范（严禁混淆）

| 代号 | 含义 | 来源与范围 | 核心说明 |
| :--- | :--- | :--- | :--- |
| **`A日`** | 海外版 / B站源日语配音 | `/大工程 柯南/b站抓的/名侦探柯南/正片/`（`1–1222`，`.mp3` + `.ass` 弹幕） | 因特辑拆分，集数比日版偏多 |
| **`A台`** | 海外版 / B站源台配国语音轨与台版字幕 | 中配正片 `1–1217`；`台配音轨/` 已提 `865` 集；本地 `data/ocr-subtitles/` 含 `701` 集（EP1–700 OCR ASS） | 与 `A日` 同源同轴，共享 B站拆分集号 |
| **`B日`** | 日版 / NetflixJP 1080p 目标源 | `/柯南 网飞/`（`1–1067` 仅缺 4 集）；已提 `.m4a` 覆盖 `1–123` 及 `124–964`（缺 `219–262`） | **唯一目标时间轴基准** |
| **`B台`** | 对齐到 `B日` 时间轴后的最终成品 | 本地 `output/` 及云端 `/大工程 柯南/输出*/` | 包含对齐音轨、台版字幕、同轴弹幕 |

### 映射表铁律（最高优先级）
- 映射表数据结构**必须**为 **`{ "B日EP": [A日EP, ...] }`**（反转萌娘百科原始 `{海外版→日版}` 表）：当前 `mappings/b_to_a_mapping_1-123.json` 已预置 `1–123` 集参考版，全量跑批前需构建并校验全集 `mappings/b_to_a_mapping.json`（可辅以 `mappings/目录.xlsx`、`目录1.xlsx` 与 `shift_values.txt` 核对）。
- 仅 `1–123` 区间就有 **112/123 集存在偏移**；全集约 **36 组特辑合并**（例如 `11 → [11, 12]`、`174 → [185, 186, 187, 188]`）。
- **跑批前必须做标题一致性抽检**（典型校验锚点：`B34 山庄绷带怪人(上) ↔ A35`，**绝非 `A33`**）。

---

## 3. 对轴核心原则：Sushi 间接对轴

- **严禁跨语言直接对轴**：禁止 `A台 → B日` 或 `A台 → A日` 直接用 Sushi 计算偏移（历史实测跨语言波形匹配会渐变漂移失败）。
- **唯一标准路径**：
  1. 同语言计算偏移：**`A日 → B日`**（`--src A_jp.wav --dst B_jp.wav`），输出分段偏移 `EP{B}_shift.txt`。
  2. 将同一份 `EP{B}_shift.txt` 反推套用到 **`A台` 音轨**、**台版字幕** 与 **弹幕** 上。
- **偏移符号约定**：
  - **`+s`（正数）**：`B日` 该段声音比 `A日` 更晚 → `A` 需**后移 / 补静音 `+s` 秒**。
  - **`-s`（负数）**：`B日` 该段声音比 `A日` 更早 → `A` 需**前移 / 裁剪 `|s|` 秒**。

---

## 4. 目录结构契约

```text
/Users/dingyi/柯南/
├── AGENTS.md                 # 本宪法文件（严控 < 18 KB，防自动截断）
├── README.md                 # 项目总览与快速上手
├── .gitignore                # 忽略大媒体、临时 WAV、.venv、凭据与本地账本
├── tools/
│   ├── sushi-bee/            # 主力对轴与偏移应用工具（Python 3.12）
│   └── legacy-sushi-mbp/     # 历史 MBP 脚本归档（只读参考）
├── mappings/
│   ├── b_to_a_mapping_1-123.json # 现存 1–123 集参考映射（含目录 xlsx 与记录）
│   └── b_to_a_mapping.json       # 待补齐的全集标准反向映射 {B日EP: [A日EP, ...]}
├── data/
│   ├── ocr-subtitles/        # 本地 701 集台版 OCR ASS（EP1–700）
│   └── sample-inputs/        # Phase 1 验证用样本输入
├── docs/
│   ├── 00-INDEX.md           # 文档导航中心
│   ├── 01-cloud-assets-catalog.md
│   ├── 02-alignment-architecture.md
│   ├── 03-subtitle-danmaku-sync.md
│   └── legacy/               # 历史调研与旧文档（仅供溯源）
├── work/                     # 临时解码 WAV 与中间文件（可随时重建/清理）
└── output/                   # 最终产物：音轨、字幕、弹幕、shifts、QA 报告
```

> **数据分层铁律**：源代码与轻量元数据（`tools/`、`mappings/`、`docs/`、`shifts/`、`qa_summary.json`）纳入 Git 管理；大体积音视频、临时 WAV 与下载缓存绝不入库。

---

## 5. 两阶段路线图与硬件红线

### Phase 1 — 本机 MacBook Pro（当前阶段：修 Bug + 跑通流程 + 质量验收）
- 环境：macOS arm64、`ffmpeg 9.0.2`、`uv 0.11.25`、约 `192 GiB` 可用磁盘。
- **Python 环境红线**：系统默认 `python3` 为 `3.15.2`（无 `cv2`/`numpy`/`scipy`），**必须**使用 `uv venv --python 3.12 .venv` 创建 Python 3.12 虚拟环境安装 `tools/sushi-bee`（与 Mac mini 的 `Python 3.12.12` 对齐）。
- 首批验证集（4 类必测）：
  1. 常规单集：`EP1`、`EP2`
  2. 特辑合并集：`EP11 → [11, 12]`
  3. 124+ 区间集：`EP124` 或 `EP175`（验证 Fabre-RAW 命名与映射）
  4. 端到端核验：与网飞视频混流/波形边界抽检音画同步 + 台版字幕补全迁移 + 弹幕同轴输出。

### Phase 2 — 闲置 Mac mini（后续阶段：纯脚本零 AI 算力全自动批处理）
- 主机：`192.168.3.6`，macOS arm64，`python3.12`，`ffmpeg`，`BaiduPCS-Go v4.0.2-dev`。
- **硬约束**：**仅 ~55 GiB 剩余内盘，无外接盘，不安装 Antigravity，不调用任何 LLM API**。
- **架构要求**：
  - 纯确定性 Python 状态机 + SQLite 账本：`pending → downloaded → shifted → applied → verified → uploaded → cleaned`。
  - **滚动小批次**：每批 `5–10` 集，本地临时峰值严格压制在 **`≤ 5 GB`**。
  - **按需拉取**：仅拉取音轨、字幕、弹幕；仅缺 `.m4a` 的 `219–262` 与 `965–1067` 单集临时流式/拉取 MKV 抽音轨后**立即删 MKV**。
  - **强防丢盘闭环**：每批完成 → `BaiduPCS-Go upload --norapid` 上传 → `BaiduPCS-Go ls -l` 校验落盘 → 本地 `git commit` 偏移值/账本 → **最后才允许清理本批临时文件**。
  - **异常处理**：Mac mini 零 AI 介入，异常写入 `needs_review.md`；仅由 **MacBook Pro（Antigravity）** 异步拉取报告与样本排查。

---

## 6. Phase 1 必修已知 Bug 清单

在跑任何批量验证前，必须先修复 `tools/sushi-bee` 以下遗留缺陷：
1. **`sushibee/core/shift_applier.py` 多段音频混编损坏 Bug**：
   - 旧代码在 `shift >= 0` 分支用 `adelay` 编码为 PCM WAV，而在 `shift < 0`/tail 分支用 `-c copy`，随后 `concat -c copy` 拼入 `.mp3`/`.m4a` 会导致容器损坏与时间戳错乱。
   - **修复标准**：全段统一解码到相同采样率与声道的 PCM WAV（`anullsrc` 补静音 + `atrim` 裁剪），`concat` 合并为完整 WAV 后，按 `B日` 精确时长补/裁尾，**最后单次高质量编码**输出 `.m4a`（AAC）或 `.mp3`。
2. **`tools/apply_shift.py` 分集 `time_offset` 探错文件 Bug**：
   - `i > 0` 时旧逻辑误探测当前分片 `i` 的时长；**必须改为累加前一分片 `i - 1` 的时长**。
3. **`sushibee/cli/main.py` 参数漂移与透传缺失**：
   - 补齐 `time_offset` 透传，统一 CLI 参数与文档说明。

---

## 7. 运行参数、质量门禁与操作铁律

### Sushi 标准基线参数
- **采样率红线**：严禁低于 `12000 Hz`（`8000 Hz` 在 `--window 30` 下必触发 `cv2.matchTemplate` 断言崩溃）。
- **标准解码与调用**：`12000 Hz` 单声道 `pcm_s16le`，`probe_interval=0.5s`，`--max-ts-duration 0.01 --max-ts-distance 0.01 --window 30 --max-window 60`，单集超时 `timeout=900s` 并捕获 `TimeoutExpired`。

### 三级质量门禁（Tier A / B / C）
| 等级 | 判定条件 | 处置策略 |
| :--- | :--- | :--- |
| **`Tier A (PASS)`** | 有效率 ≥ `50%`，段间合理，成品时长与 `B日` 误差 ≤ `0.5s`，且二次确定性校验（对齐前后交叉验证 / 静音与人声包络边界）通过 | 正常入库、上传并标记 `verified` |
| **`Tier B (WARN)`** | 有效率 `5%–50%`，或 `<5%` 但 `|shift| ≤ 0.5s`（原本几乎同步），或出现大静音填充/短碎段 | 生成产物但写入 `needs_review.md` 供抽检 |
| **`Tier C (FAIL)`** | 超时、`valid_rate < 5%` 且 `|shift| > 2s`、漂移发散（如 `-0.4 → -571`）、或 `|dur_A - dur_B| > 60s`（疑似映射错位） | 阻断上传，入异常队列，触发重试阶梯或交 MBP 人工+AI 诊断 |

### 运维与工具铁律
1. **严禁使用 Docker / OrbStack**（高并发下 socket 易崩溃，统一原生 Python + ffmpeg）。
2. **中文路径批拷贝**统一用 Python `shutil.copy2()`，禁止在 shell 中手拼 `cp`/`rsync` 易出错的 CJK 转义。
3. **`BaiduPCS-Go` 规范**：
   - CLI 路径 `/opt/homebrew/bin/BaiduPCS-Go`（`v4.0.2-dev`），操作前先执行 `BaiduPCS-Go who && BaiduPCS-Go quota`。
   - 下载失败回退 `--mode pcs`；上传**必须先 `mkdir`、必带 `--norapid`、并用 `BaiduPCS-Go ls -l` 验盘**。
   - **禁止裸跑 `BaiduPCS-Go ls /`**（易触发大目录或风控）。
4. **先备份验盘再清理**：未完成云端 `ls -l` 核验与本地 `git commit`，严禁删除任何批次输入或计算产物。

---

## 8. 安全与凭证红线（ZERO SECRETS）

- **严禁**在代码、Markdown 文档、日志、提交记录或聊天输出中写入或打印任何 `BDUSS`、`STOKEN`、Cookie、密码、网盘登录凭据或内嵌 Gitea Token/密码。
- 需要检查登录状态时，仅使用 `BaiduPCS-Go who`（不查看、不回显配置文件明文）。

---

## 9. 文档导航

- 总索引与阅读顺序：[docs/00-INDEX.md](docs/00-INDEX.md)
- 百度网盘全量资产与缺口清单：[docs/01-cloud-assets-catalog.md](docs/01-cloud-assets-catalog.md)
- 对轴架构、Bug 修复、质量门禁与 Mac mini 批处理：[docs/02-alignment-architecture.md](docs/02-alignment-architecture.md)
- 台版字幕补全与弹幕同轴规范：[docs/03-subtitle-danmaku-sync.md](docs/03-subtitle-danmaku-sync.md)
- 人类入门与快速开始：[README.md](README.md)
