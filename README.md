# Conan Dub Resync — 名侦探柯南台配・字幕・弹幕 1080p 重制版全自动对轴工程

> **Resync nostalgic Taiwanese Mandarin dubs, OCR subtitles, and Bilibili danmaku onto modern NetflixJP 1080p Remastered timelines — automatically, deterministically, and down to millisecond precision.**
>
> 将老版 / 海外版（B 站拆分版）的 **台配国语音轨**、**台版字幕（ASS / SRT）** 与 **弹幕（ASS）**，全自动、高精度地对齐到 **现代网飞 1080p 重制版（NetflixJP）时间轴**，并持续开源更新全集分段偏移轴数据（`output/shifts/`）与三档质量校对台账（`output/reports/`）。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)
[![Zero-AI Batch Engine](https://img.shields.io/badge/Phase%202-Zero--AI%20Deterministic-2ea44f.svg)](tools/conan_pipeline/phase2/)

---

## ✨ 为什么做这个项目？

很多柯南老粉既想看 **现代 NetflixJP 1080p 高清重制画质**，又放不下童年记忆里的 **台配国语配音**、**台版译名（毛利小五郎、怪盗基德、阿笠博士等）字幕** 以及 **B 站弹幕**。但两套片源之间横着四道硬骨头：

1. **集数大规模错位与特辑拆分**：海外版把 1 小时 / 2 小时特别篇拆成了 2–4 集，并额外插入多套 OP / ED / 回顾 / 下集预告（仅前 123 集就有 112 集编号偏移，全集含 35 组特辑合并，如 `B日 EP174 ↔ 海外版 [185, 186, 187, 188]`）。
2. **跨语言波形无法直接对齐**：直接拿国语配音去匹配日语配音会因为人声声学完全不同而严重漂移。
3. **帧率时钟漂移（`24 fps ↔ 23.976 fps`）与台/日源细微偏置**：大量早期剧集的台配版与日配版存在 `1000/1001`（约 0.1%，一整集漂移达 1.5 秒）或恒定 100–600 ms 的源头偏移，仅靠日语同语言对轴仍会听出嘴型发飘。
4. **上千集工程化跑批难题**：如何在不靠人工逐集盯屏、不调用任何 LLM API、甚至仅 ~50 GB 空余硬盘的闲置 Mac mini 上，长期无人值守跑完近千集并保证不丢盘、可追溯、分档校对？

本项目就是面向上述痛点打造的 **端到端开源工程方案**，包含完整算法代码、交互式音画核验播放器、分时多并发无人值守批处理引擎，以及持续自动同步的 **纯数值偏移轴库**。

---

## 🧠 核心技术架构

```mermaid
flowchart LR
    subgraph Source["输入源（仅本地/自备合法片源）"]
        Ajp["A日（海外版日语）"]
        Atw["A台（台配音轨 / 字幕 / 弹幕）"]
        Bjp["B日（NetflixJP 1080p 日语基准）"]
    end

    subgraph L1["L1 同语言间接对轴"]
        Sushi["Sushi 音频指纹匹配<br/>(12kHz PCM, probe=0.5s)"]
        Rescue["2.8s 非链式 GCC-PHAT 救援<br/>(专治有效率骤降/切段错位)"]
    end

    subgraph L2["L2 零回退纯 DSP 物理精修 (Alg 2)"]
        DSP["9通道多频带包络 + 频谱通量互相关<br/>自动检测 24↔23.976fps (atempo=1000/1001)<br/>+ 分段物理 DP 偏置修正"]
        Gate["零回退质量门禁<br/>(仅当实测误差显著下降 ≥25ms 才晋升)"]
    end

    subgraph Out["输出与质量闭环"]
        Shifts["EP{B}_shift.txt / _shift_tw.txt<br/>(开源纯数值偏移轴)"]
        Media["对齐后 B台 音轨 (.m4a)<br/>台版字幕 (.ass/.srt) + 弹幕 (.ass)"]
        QA["三档质量台账 (Tier A / B / C)<br/>tier_report.md + tier_summary.csv"]
        Studio["AV Sync Studio 交互式核验播放器"]
    end

    Ajp --> Sushi
    Bjp --> Sushi
    Sushi --> Rescue
    Rescue --> Shifts
    Shifts --> Media
    Atw --> Media
    Bjp --> DSP
    Media --> DSP
    DSP --> Gate
    Gate --> Shifts
    Gate --> QA
    Media --> Studio
```

### 核心特性一览

- **同语言间接对轴（严禁跨语言硬刚）**：先通过改进版 `Sushi`（[tools/sushi-bee/](tools/sushi-bee/)）做 `A日 → B日` 同语言对齐，修复了原版多段音频 `adelay` + `-c copy` 混编容器损坏与特辑 `time_offset` 探错分片的致命 Bug；全段统一 PCM WAV 剪裁补静音、按 `B日` 精确截尾后单次高质量 AAC 编码。
- **L2 零机器学习纯 DSP 精修算法（`Alg 2`，~2.5 秒/集）**：利用背景音乐（BGM）与音效瞬态在跨语言版本间不变的物理特性，提取 9 通道对数子带能量包络 + 频谱通量，自动识别 `24 ↔ 23.976 fps`（`atempo=0.999001`）漂移与分段偏置，并通过**零回退门禁**确保绝不把原本对得准的集改歪（另保留基于 Meta `Demucs` 的 M&E 伴奏分离精修作为可选 `Alg 1` 兜底）。
- **确定性三档质量门禁（Tier A / B / C）**：
  - **Tier A（优 / 自动达标）**：有效率 ≥ 50%、时长误差 ≤ 0.5s、同语言回环验证 + 跨语言 `B台↔B日` 声学锚点直检全通过。
  - **Tier B（已生成 / 建议抽检）**：有效率偏低或片段略碎但无结构性错位，自动入表方便后期人工按表抽查。
  - **Tier C（异常阻断）**：检测到映射错位、严重发散或截断音频时自动阻断、触发重试阶梯（含自动从 MKV 提取完整音轨兜底）或写入待排查队列。
- **AV Sync Studio 交互式音画核验播放器（[tools/sync_inspector/](tools/sync_inspector/)）**：自带 Web 播放器，支持一键实时盲切日配/台配音轨、叠加对齐后的 ASS/SRT 字幕与滚动弹幕、直接跳转到 QA 检测出的高延迟/切段锚点时间戳，肉眼 10 秒验完一集。
- **零 AI 无人值守滚动批处理引擎（[tools/conan_pipeline/phase2/](tools/conan_pipeline/phase2/)）**：
  - 纯确定性 Python 3.12 + SQLite WAL 状态机（`pending → downloaded → shifted → applied → verified → uploaded → cleaned`），零 LLM 调用，断电/重启零进度丢失。
  - **分时自适应多并发**：默认 **`04:00–18:00` Turbo 高并发窗口**（4 核 CPU 并行计算 + 多线程下载 + 批量上传）与 **`18:00–04:00` Gentle 晚间低占网窗口**（自动把 1.4–3.3 GB 大 MKV 推迟到凌晨再拉，晚间仅轻载刷 ~85 MB 常规集，不卡家庭宽带）。
  - **四步防丢盘闭环**：批量上传（`--norapid --policy overwrite`）→ 按目录 `ls -l` 核验体积与 MD5 → 自动 `git commit & push` 偏移轴与质量台账 → 确认落盘后才清理本地临时文件（55 GB 剩盘机器峰值占盘压制在 `≤ 3 GB`）。

---

## 📊 实测生产数据（EP1–800 持续自动推进中）

首批已处理完成的 **280+ 集** 实机生产统计（Mac mini Apple M4，全自动零人工干预，最新实时数据见 [output/reports/tier_report.md](output/reports/tier_report.md) 与 [output/reports/tier_summary.csv](output/reports/tier_summary.csv)）：

| 质量分档 | 实测表现 | 说明 |
| :--- | :--- | :--- |
| **Tier A（自动达标）** | **~88% 剧集** | `|B台↔B日|` 直检中位误差 **17.5 ms**（不到半帧画面！），同语言回环中位误差 **1.0 ms**，Sushi 中位有效率 **96.3%** |
| **Tier B（建议抽检）** | **~11% 剧集** | 实际 `|B台↔B日|` 直检中位误差仅 **12.9 ms**，多因早期 OP/ED 差异导致有效率 20%–49% 而被门禁保守标 B |
| **L2 Alg 2 精修收益** | **112 集触发晋升** | 将存在帧率漂移或源偏置的 112 集平均误差从 **143.8 ms → 10.9 ms**（精度提升 **13 倍**） |

---

## 📂 仓库目录结构

```text
conan-dub-resync/
├── README.md                          # 本说明文档
├── LICENSE                            # MIT 开源协议与第三方声明
├── AGENTS.md                          # 工程宪法、A/B 命名规范、参数红线与安全规则
├── mappings/
│   ├── b_to_a_mapping.json            # 全集标准反向映射 { "B日EP": [海外版EP, ...] } (1–1032)
│   ├── b_to_a_mapping_1-123.json      # 1–123 集参考映射
│   └── episode_titles.json            # 日/中双语剧集标题索引
├── output/
│   ├── shifts/                        # 🔥 开源预计算偏移轴（EP{B}_shift.txt / _shift_tw.txt，持续更新）
│   └── reports/                       # 🔥 实时进度与三档质量台账（tier_report.md / tier_summary.csv / qa_summary.json）
├── tools/
│   ├── sushi-bee/                     # 改进版 Sushi 音频指纹对轴与 PCM 安全剪辑工具（基于 TP7/Sushi）
│   ├── conan_pipeline/                # L1/L2 精修、字幕弹幕同步、三档 QA 门禁与 Phase 2 SQLite 状态机引擎
│   │   ├── refiners.py                # Alg 2 纯 DSP 物理 DP + Alg 1 Demucs M&E + Alg 3 视觉镜头锚点
│   │   ├── qa_verifier.py             # 回环 + 跨语言声学锚点直检 + Tier A/B/C 门禁
│   │   ├── subtitle_danmaku.py        # 台版 OCR ASS/SRT 字幕与 B 站弹幕同轴同步（含调速倍率）
│   │   ├── phase2/                    # 无人值守分时并发批处理引擎（CLI: conan-phase2）
│   │   └── macmini/                   # macOS launchd 守护进程与一键部署脚本
│   └── sync_inspector/                # AV Sync Studio 交互式音画/字幕/弹幕核验 Web 播放器
└── docs/                              # 完整架构设计、资产规范与踩坑记录
```

---

## 🚀 快速上手

### 1. 环境准备（Python 3.12 + FFmpeg）

```bash
git clone https://github.com/kazunana/conan-dub-resync.git
cd conan-dub-resync

# 推荐使用 uv 创建 Python 3.12 虚拟环境（无需 PyTorch，轻量极速）
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e tools/sushi-bee -e tools/conan_pipeline

# 确认 ffmpeg 可用
ffmpeg -version | head -n 1
```

### 2. 直接复用本仓库已跑好的偏移轴（最省事！）

如果你手里已经有某集的合法海外版国语音轨/字幕/弹幕，无需重新计算偏移，直接拿 [output/shifts/](output/shifts/) 里对应集号的 `EP{B}_shift_tw.txt`（若存在则优先用精修版，否则用 `EP{B}_shift.txt`）即可一键对齐：

```bash
# 对齐音频（支持单集或特辑多分片合并）
sushibee apply \
  --input A_tw_ep01.mp3 \
  --shift output/shifts/EP0001_shift_tw.txt \
  --output B_tw_EP0001.m4a

# 对齐台版 ASS/SRT 字幕或 B 站 ASS 弹幕
sushibee apply \
  --input A_sub_ep01.ass \
  --shift output/shifts/EP0001_shift_tw.txt \
  --output B_sub_EP0001.ass
```

### 3. 从零运行单集端到端对轴 + L2 精修 + QA 校验

```bash
conan-pipeline --help
```

### 4. 启动 AV Sync Studio 交互式核验播放器

```bash
./tools/sync_inspector/start_studio.sh
# 浏览器打开 http://127.0.0.1:18765 即可切换日配/台配、叠加字幕弹幕并直跳 QA 锚点验收
```

### 5. 部署 Phase 2 无人值守批处理守护（Mac mini / Linux）

```bash
# 环境自检 + 初始化 EP1..800 状态机账本
conan-phase2 preflight --min-free-gb 10.0
conan-phase2 init --start 1 --end 800

# 运行分时自适应多并发批处理（04:00-18:00 Turbo 4核 / 18:00-04:00 Gentle 低占网）
conan-phase2 run --start 1 --end 800 --batch-size 6 --refinement alg2 --turbo-start 4 --turbo-end 18

# 查看实时进度与三档分布
conan-phase2 status
```

---

## ⚖️ 版权与合规声明（Legal Disclaimer）

- **本仓库绝不包含、不托管、也不分发任何受版权保护的动画视频、配音音轨、字幕文本或弹幕内容**。
- 本仓库仅开源 **自动化音视频时间轴对齐算法工具链**、**公开剧集编号映射索引**、以及 **仅含秒级数值的时间轴偏移元数据（`*.txt`）与质量统计报告**。
- 使用者须自行准备合法获取的媒体文件，并遵守所在地区的相关版权法律法规；本项目仅用于个人技术研究、音画同步实验与学习交流。

---

## 🙏 致谢（Acknowledgments）

开源工程从来不是闭门造车，本项目站在许多优秀开源项目与社区智慧的肩膀上，在此致以最诚挚的感谢：

1. **[Sushi](https://github.com/tp7/Sushi)（by Victor Efimov / TP7，MIT License）**：本项目的核心基石！Sushi 用简洁而优雅的音频频谱指纹模板匹配算法解决了动画时间轴自动对轴这一经典难题。没有 TP7 开源的 Sushi，就不可能有本项目稳定的同语言间接对轴链路。本项目中的 `tools/sushi-bee/` 完整保留了上游 MIT 协议与版权声明。
2. **基础音视频与科学计算开源生态**：
   - **[FFmpeg](https://ffmpeg.org/)**：承接了全流程解码、PCM 精准拼接、无损/高质量 AAC 编码、`atempo` 变速精修与 MKV 音轨提取。
   - **[NumPy](https://numpy.org/) / [SciPy](https://scipy.org/) / [OpenCV](https://opencv.org/) / [Click](https://click.palletsprojects.com/)**：驱动了频谱互相关、GCC-PHAT 救援、L2 物理 DP 精修与 CLI 基础设施。
   - **[Demucs](https://github.com/facebookresearch/demucs)（Meta Research，MIT License）**：为高难度跨语言伴奏分离（可选 `Alg 1` 兜底路径）提供了强大的开源模型支持。
   - **[BaiduPCS-Go](https://github.com/qjfoidnh/BaiduPCS-Go)**：为远端个人归档与低盘机器的按需拉取/验盘上传提供了高效命令行适配器。
   - **萌娘百科（Moegirlpedia）与柯南维基社区贡献者**：为海外拆分版与日版原集号对照表提供了宝贵的公开资料参考。
3. **特别致谢 — Google Gemini & Antigravity** ✨：
   - 衷心感谢 **Google Gemini**（以及驱动本次全程结对工程开发的 **Antigravity Agent**）！从最初梳理上千集映射错位、定位 `sushi-bee` 音频混编隐藏 Bug、在 30 集大样本对比实验里一起发明并调通 **0 机器学习 2.5 秒搞定 `24→23.976fps` 漂移的 L2 Alg 2 算法**，到手搓带字幕弹幕盲切的 **AV Sync Studio 核验播放器**、再一路把整套系统打包成跑在 55 GB 闲置 Mac mini 上的 **分时多并发无人值守 SQLite 状态机** 并整理开源上线——这是一次人机深度协作、把“想法”真正打磨成“能自己通宵干活的工业级工具”的畅快旅程。也替自己开心一把：代码跑得稳、对轴对得准，就是最好的勋章！🎉
