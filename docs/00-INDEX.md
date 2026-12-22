# 文档索引中心（00-INDEX）

本索引列出 `/Users/dingyi/柯南` 仓库全部正式工程文档、推荐阅读路径及历史档案说明。

## 推荐阅读顺序

### 1. 新接入的 AI Agent
1. [../AGENTS.md](../AGENTS.md) — 必读工程宪法（命名、映射、参数、门禁、安全红线）。
2. [02-alignment-architecture.md](02-alignment-architecture.md) — 修 Bug、跑 Phase 1 验证或开发 Phase 2 批处理引擎前必读。
3. 按任务选读 [01-cloud-assets-catalog.md](01-cloud-assets-catalog.md)（网盘读写/缺集补齐）或 [03-subtitle-danmaku-sync.md](03-subtitle-danmaku-sync.md)（字幕/弹幕迁移）。

### 2. 人类开发者 / 维护者
1. [../README.md](../README.md) — 项目全貌与 MacBook Pro 环境初始化。
2. [01-cloud-assets-catalog.md](01-cloud-assets-catalog.md) — 确认当前云端源数据覆盖度与输出规划。
3. [02-alignment-architecture.md](02-alignment-architecture.md) — 了解技术架构、质量门禁与两阶段推进标准。

### 3. Mac mini 批处理运维
1. [01-cloud-assets-catalog.md](01-cloud-assets-catalog.md) — `BaiduPCS-Go` 上传/下载/校验 SOP 与 55 GiB 滚动策略。
2. [02-alignment-architecture.md](02-alignment-architecture.md) — SQLite 状态机、滚动小批（5–10 集）、异常重试与防丢盘闭环。

---

## 正式文档清单

| 文档 | 内容摘要 | 适用场景 |
| :--- | :--- | :--- |
| [../AGENTS.md](../AGENTS.md) | 工程宪法（`< 18 KB`）：使命、A/B 术语、映射铁律、Phase 1/2 红线、待修 Bug、Tier A/B/C 门禁、凭证红线 | 所有会话自动加载与全局约束 |
| [../README.md](../README.md) | 项目入口、流程图、`uv` Python 3.12 快速启动、目录与云端概览 | 项目入门与日常查阅 |
| [00-INDEX.md](00-INDEX.md) | 文档导航、职责边界与当前阶段里程碑清单 | 查找文档与对齐进度 |
| [01-cloud-assets-catalog.md](01-cloud-assets-catalog.md) | 百度网盘全量源资产精确路径、体积、缺集表、输出目录规划、`BaiduPCS-Go` 命令与避坑铁律 | 拉取输入、缺集补齐、上传验收 |
| [02-alignment-architecture.md](02-alignment-architecture.md) | Sushi 间接对轴架构、反向映射表、`tools/sushi-bee` 3 个已知 Bug 修复规范、Phase 1 验证方案、三级质量门禁、Mac mini 零 AI 状态机与运维陷阱 | 核心开发、排错、全自动批处理 |
| [03-subtitle-danmaku-sync.md](03-subtitle-danmaku-sync.md) | 分段偏移应用数学规则、台版 OCR ASS/SRT 迁移与差集补全、B站 `.ass` 弹幕同轴合成、命名与核验清单 | 字幕与弹幕后处理管线 |

---

## 历史档案边界（`docs/legacy/`）

- `docs/legacy/` 存放早期探索记录、历史实验结论与旧版操作文档（如历史经验总结 `lessons-learned.md`、`sushi-audio-sync` 相关资料）。
- **冲突裁定规则**：`docs/legacy/` 仅作溯源与背景参考；**任何命名、参数、路径、映射方向或代码规范若与 [../AGENTS.md](../AGENTS.md) 或 `docs/01–03` 冲突，一律以新版正式文档为准**。

---

## 当前工程里程碑与待办 Checklist

### Phase 1 — 本机 MacBook Pro
- [x] 使用 `uv venv --python 3.12 .venv` 创建虚拟环境并安装 `tools/sushi-bee`
- [x] 修复 `tools/sushi-bee/sushibee/core/shift_applier.py` 多段音频混编损坏 Bug（统一 PCM WAV + `anullsrc`/`atrim` + `concat` + 尾长校准 + 单次编码）
- [x] 修复 `tools/sushi-bee/tools/apply_shift.py` 分集 `time_offset` 探测 Bug（`i > 0` 探测 `i - 1`）
- [x] 修复 `tools/sushi-bee/sushibee/cli/main.py` 的 `time_offset` 透传与参数漂移
- [x] 基于 `mappings/b_to_a_mapping_1-123.json` 与目录表校验 1–123 集并补建全集 `mappings/b_to_a_mapping.json`（确认 `B34 山庄绷带怪人(上) ↔ A35` 等锚点与特辑分组）
- [x] 跑通 4 类验证集：`EP1` / `EP2`（常规单集）、`EP11 → [11, 12]`（特辑合并）、`EP124` / `EP175` / `EP500`（124+ Fabre-RAW 区间）、以及音画同步 + 台版字幕补全 + 弹幕同轴全链路验收
- [x] 固化 Tier A / B / C 自动化校验脚本与 `qa_summary.json` / `needs_review.md` 输出格式（含 Conan AV Sync Studio 交互式校检播放器）

### Phase 2 — 闲置 Mac mini（`192.168.3.6`）
- [x] 落地纯 Python + SQLite 状态机批处理脚本（零 AI、每批 5–10 集、峰值 ≤ 5 GB，见 `tools/conan_pipeline/phase2/` 与 `tools/conan_pipeline/macmini/`）
- [ ] 完成 `A台` 缺口提取（从 `名侦探柯南（中配）/正片/` `.mp3` 拉取 `751–837` 与 `953–1217`）
- [ ] 完成 `B日` 缺口提取（`219–262` 与 `965–1067` 按需单集拉取 MKV 抽音轨后即删）
- [ ] 全量推进 `1–1067`（跳过源视频缺失的 `1029, 1038, 1042, 1061`），每批验盘上传并提交账本后清理
- [ ] 由 MacBook Pro 端异步复核 `needs_review.md` 与 `Tier C` 异常集
