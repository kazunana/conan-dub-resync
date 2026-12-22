# conan-dub-resync

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)

《名侦探柯南》海外/台版配音、字幕与弹幕向 NetflixJP 1080p 重制版时间轴自动对齐的完整工程方案与预计算偏移轴库。

本仓库合并了两个关联组件：
- **`tools/sushi-bee/`**：基于 [Sushi](https://github.com/tp7/Sushi) 与 FFmpeg 的通用音轨/字幕分段对轴工具（提供 `sushibee` CLI 与 PyQt6 GUI，可独立用于任意动画的时间轴对齐）。
- **`tools/conan_pipeline/` & `tools/sync_inspector/`**：面向《名侦探柯南》全集的映射构建、L2 纯 DSP 漂移精修、三档确定性 QA 门禁、交互式音画核验播放器以及无人值守 SQLite 批处理引擎。

---

## 背景与核心问题

将海外发行版（B 站拆分版）的台配音轨、台版 OCR 字幕（ASS/SRT）与弹幕（ASS）迁移至 NetflixJP 1080p 重制版画面时，存在四个主要技术障碍：

1. **集数错位与特辑拆分**：海外版将 1 小时 / 2 小时特别篇拆分为 2–4 集，并插入额外 OP/ED/前情提要与预告（前 123 集有 112 集编号偏移，全集共 35 组特辑合并，如日版 `EP174` 对应海外版 `[185, 186, 187, 188]`）。
2. **跨语言波形不匹配**：直接以国语配音波形对齐日语配音容易产生渐进漂移。
3. **帧率漂移与源偏置**：部分早期剧集的台配与日配源之间存在 `24 ↔ 23.976 fps`（`1000/1001`）速率差或 100–600 ms 固定偏置，仅凭日语同语言对齐仍会残留听感误差。
4. **大规模无人工干预跑批**：需在无 LLM 调用、低可用存储（~50 GB SSD）的常驻主机上稳定处理近千集，并保障断电可恢复、落盘可校验、结果可分级复核。

---

## 系统架构

```mermaid
flowchart LR
    subgraph Input["本地输入（用户自备合法片源）"]
        Ajp["A日 (海外版日语)"]
        Atw["A台 (台配音轨 / 字幕 / 弹幕)"]
        Bjp["B日 (NetflixJP 日语基准)"]
    end

    subgraph L1["L1 同语言间接对轴 (sushi-bee)"]
        Sushi["Sushi 音频指纹匹配\n12kHz PCM, probe=0.5s"]
        Rescue["2.8s 非链式 GCC-PHAT 救援"]
    end

    subgraph L2["L2 零回退纯 DSP 精修 (conan_pipeline)"]
        DSP["9通道对数子带包络 + 频谱通量互相关\n自动检测 24↔23.976fps 与分段偏置"]
        Gate["零回退质量门禁\n(实测误差显著下降 ≥25ms 方晋升)"]
    end

    subgraph Output["输出与核验"]
        Shifts["output/shifts/\nEP{B}_shift.txt / _shift_tw.txt"]
        Media["对齐后 B台 音轨 / 字幕 / 弹幕"]
        QA["output/reports/\nTier A / B / C 质量台账"]
        Studio["AV Sync Studio\n交互式音画核验播放器"]
    end

    Ajp --> Sushi
    Bjp --> Sushi
    Sushi --> Rescue --> Shifts
    Shifts --> Media
    Atw --> Media
    Bjp --> DSP
    Media --> DSP --> Gate --> Shifts
    Gate --> QA
    Media --> Studio
```

### 主要模块说明

1. **通用对轴层（`tools/sushi-bee/`）**
   - 封装 TP7 `Sushi` 与 `ffmpeg`，支持多段非线性时间轴偏移、特辑多分片合并、WAV 转码缓存、映射表校验/反转，提供 CLI 与 PyQt6 桌面界面。
   - 修复了多段音频拼接时 `adelay` 与 `-c copy` 混编导致的容器损坏问题（改为全段统一 PCM WAV 裁剪/补静音、按 `B日` 精确截尾后单次编码），以及多分片 `time_offset` 累加错误。
2. **L2 精修与 QA 门禁层（`tools/conan_pipeline/`）**
   - **L2 纯 DSP 物理 DP 精修（`alg2_dsp_dp`）**：不依赖神经网络（~2.5 s/集），基于背景音乐与音效瞬态的跨语言不变性，自动估计 `atempo=1000/1001` 速率因子与分段微调偏移；另提供基于 Meta `Demucs` 的伴奏分离精修（`alg1`）作为可选兜底。
   - **三档质量分级**：结合有效率、时长误差、`A日→B日` 回环验证及 `B台↔B日` 跨语言声学锚点直检，自动归类为 **Tier A（达标）**、**Tier B（可用，建议抽检）**、**Tier C（阻断/待排查）**。
   - **无人值守批处理引擎（`phase2/`）**：SQLite WAL 状态机（`pending → downloaded → shifted → applied → verified → uploaded → cleaned`），支持分时自适应并发（默认 `04:00–18:00` Turbo 高并发，`18:00–04:00` Gentle 低占网并推迟大体积 MKV 提取）、按目录批量 `ls -l` 体积与 MD5 验盘、自动 Git 提交偏移轴与质量台账，以及清理前强校验闭环。
3. **交互式音画核验工具（`tools/sync_inspector/`）**
   - 本地 Web 播放器，支持日配/台配音轨实时切换、对齐后 ASS/SRT 字幕与弹幕叠加渲染，以及直接跳转至 QA 检出的锚点时间戳进行人工抽检。

---

## 批处理实测统计

当前 `EP0001–EP0800` 正在后台持续滚动处理并自动更新仓库内的偏移轴与质量台账。基于首批已完成统计的 280 余集实测结果（实时全量明细见 [output/reports/tier_report.md](output/reports/tier_report.md) 与 [output/reports/tier_summary.csv](output/reports/tier_summary.csv)）：

| 分档 | 占比 | `\|B台↔B日\|` 直检误差（中位 / 均值） | 回环误差（中位） | Sushi 有效率（中位） |
| :--- | :---: | :---: | :---: | :---: |
| **Tier A** | ~88% | 17.5 ms / 20.2 ms | 1.0 ms | 96.3% |
| **Tier B** | ~11% | 12.9 ms / 20.2 ms | 22.6 ms | 40.2% |
| **L2 Alg 2 晋升集（112 集）** | — | 误差均值由 143.8 ms 降至 10.9 ms | — | — |

---

## 目录结构

```text
conan-dub-resync/
├── README.md
├── LICENSE
├── AGENTS.md                        # 项目命名规范、参数红线与安全约束
├── mappings/
│   ├── b_to_a_mapping.json          # 全集反向映射 { "B日EP": [海外版EP, ...] } (1–1032)
│   ├── b_to_a_mapping_1-123.json    # 1–123 集参考映射
│   └── episode_titles.json          # 日/中标题对照表
├── output/
│   ├── shifts/                      # 预计算分段偏移轴 (EP{B}_shift.txt / EP{B}_shift_tw.txt)
│   └── reports/                     # 实时进度与三档质量台账 (tier_report.md / tier_summary.csv / qa_summary.json)
├── tools/
│   ├── sushi-bee/                   # 通用 Sushi + FFmpeg 对轴工具 (CLI + PyQt6 GUI)
│   ├── conan_pipeline/              # 柯南对轴管线、L2 精修、QA 门禁与 Phase 2 批处理引擎
│   └── sync_inspector/              # AV Sync Studio 交互式音画核验 Web 工具
└── docs/                            # 架构设计、资产规范与复现文档
```

---

## 快速使用

### 1. 安装依赖（Python 3.12 + FFmpeg）

```bash
git clone https://github.com/kazunana/conan-dub-resync.git
cd conan-dub-resync

uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e tools/sushi-bee -e tools/conan_pipeline

# 如需使用 sushi-bee 的 PyQt6 桌面界面：
# uv pip install -e "tools/sushi-bee[gui]"
```

### 2. 直接应用本仓库的预计算偏移轴

如已有合法片源，可直接使用 [output/shifts/](output/shifts/) 中的偏移文件（存在 `EP{B}_shift_tw.txt` 时优先使用该精修版，否则使用 `EP{B}_shift.txt`）：

```bash
# 对齐音频
sushibee apply \
  --input A_tw_ep01.mp3 \
  --shift output/shifts/EP0001_shift_tw.txt \
  --output B_tw_EP0001.m4a

# 对齐字幕或弹幕 (.ass / .srt)
sushibee apply \
  --input A_sub_ep01.ass \
  --shift output/shifts/EP0001_shift_tw.txt \
  --output B_sub_EP0001.ass
```

### 3. 独立使用 `sushi-bee` 处理其他动画

```bash
# 计算单集偏移
sushibee calc --src A_jp.mp3 --dst B_jp.m4a --output EP01_shift.txt

# 启动图形界面（需安装 [gui] 依赖）
sushibee-gui
```

### 4. 启动音画核验工具与 Phase 2 批处理引擎

```bash
# 启动交互式音画/字幕/弹幕核验播放器 (默认 http://127.0.0.1:18765)
./tools/sync_inspector/start_studio.sh

# Phase 2 环境预检、账本初始化与分时并发运行
conan-phase2 preflight --min-free-gb 10.0
conan-phase2 init --start 1 --end 800
conan-phase2 run --start 1 --end 800 --batch-size 6 --refinement alg2 --turbo-start 4 --turbo-end 18
conan-phase2 status
```

---

## 版权与免责声明

- 本仓库**不包含、不托管、不分发**任何受版权保护的动画视频、配音音轨、字幕文本或弹幕文件。
- 本仓库仅提供开源时间轴对齐工具、公开剧集编号映射索引，以及纯数值时间戳偏移元数据与质量统计报告。
- 请使用者自行确保所用媒体素材的合法来源，并遵守当地版权法律法规。

---

## 致谢

- **[Sushi](https://github.com/tp7/Sushi)**（Victor Efimov / TP7，MIT License）：提供核心音频指纹对轴算法，`tools/sushi-bee/` 基于其构建并完整保留上游协议与版权声明。
- **依赖与社区生态**：[FFmpeg](https://ffmpeg.org/)、[NumPy](https://numpy.org/)、[SciPy](https://scipy.org/)、[OpenCV](https://opencv.org/)、[Click](https://click.palletsprojects.com/)、[PyQt6](https://riverbankcomputing.com/software/pyqt/)、[Demucs](https://github.com/facebookresearch/demucs)（Meta Research，MIT License）、[BaiduPCS-Go](https://github.com/qjfoidnh/BaiduPCS-Go)，以及萌娘百科公开剧集编号资料。
- **Google Gemini**：协助完成了本项目算法设计、测试验证与批处理工程的代码实现。
