# 对轴技术架构、Bug 修复与批处理设计（02）

> 本文档定义柯南台配・字幕・弹幕对齐工程的核心算法链路、映射表规范、`tools/sushi-bee` 必修 Bug、Phase 1 验证方案、三级质量门禁（Tier A/B/C）以及 Phase 2 Mac mini 零 AI 全自动批处理架构。

## 1. 端到端数据流架构

```mermaid
flowchart TD
    Map["mappings/b_to_a_mapping.json<br/>{ B日EP: [A日EP, ...] }"] --> Planner["批次规划与标题一致性抽检"]
    Ajp["A日 日语音轨 (.mp3)"] --> Decode["统一解码: 12000 Hz 单声道 PCM WAV"]
    Bjp["B日 NetflixJP 音轨 (.m4a)"] --> Decode
    Decode --> Sushi["Sushi 同语言对轴<br/>A日 → B日 (timeout=900s)"]
    Sushi --> Shift["EP{B}_shift.txt<br/>分段偏移表 (+s 补静音 / -s 裁剪)"]

    Shift --> AudioApply["音频应用引擎<br/>全段 WAV 解码 + anullsrc/atrim<br/>+ concat + B日时长校准 + 单次编码"]
    Shift --> SubApply["字幕应用引擎<br/>台版 OCR ASS/SRT 分段平移与补全"]
    Shift --> DmApply["弹幕应用引擎<br/>B站 ASS 分段合并平移与边界裁剪"]

    Atw["A台 台配音轨 (.mp3)"] --> AudioApply
    SubIn["台版 OCR ASS / SRT"] --> SubApply
    DmIn["A日/A台 弹幕 (.ass)"] --> DmApply

    AudioApply --> Gate{"三级质量门禁<br/>Tier A / B / C"}
    SubApply --> Gate
    DmApply --> Gate

    Gate -->|Tier A PASS| Upload["BaiduPCS-Go upload --norapid<br/>+ ls -l 验盘 + git commit"]
    Gate -->|Tier B WARN| Review["上传产物 + 写入 needs_review.md"]
    Gate -->|Tier C FAIL| Retry["重试阶梯 / 阻断入异常队列<br/>交 MBP 人工 + AI 诊断"]
    Upload --> Clean["清理本批临时输入与中间 WAV"]
    Review --> Clean
```

---

## 2. 反向映射表铁律（`mappings/b_to_a_mapping.json`）

- **结构强制规范**：`{ "B日EP": [A日EP, ...] }`，例如：
  ```json
  {
    "1": [1],
    "11": [11, 12],
    "34": [35],
    "174": [185, 186, 187, 188]
  }
  ```
- **为什么必须反转**：萌娘百科原始对照表方向为 `{海外版 → 日版}`。批量对轴是以 `B日`（NetflixJP）为唯一目标集号驱动的，必须反转为 `{B日 → [A日...]}` 才能正确收集需要拼接的多个 `A日`/`A台` 分片。
- **已知偏移规模**：仅 `1–123` 区间就有 **112/123 集存在集号偏移**；全集约 **36 组特辑合并**（如 `11 → [11, 12]`、`174 → [185..188]`）。
- **跑批前必做标题抽检**：启动新区间前，必须抽检目标区间起止与关键合并集标题一致性，例如锚点 **`B34 山庄绷带怪人(上) ↔ A35`**（**绝非 `A33`**）。若出现 `|dur_A_total - dur_B| > 60s`，高度疑似映射错位，直接触发 `Tier C` 阻断。

---

## 3. Sushi 间接对轴原理与基线参数

### 为什么严禁跨语言直接对轴
历史实测表明，将 `A台`（中文国配）直接对 `B日`（日文原声）或 `A台` 对 `A日` 喂给 Sushi，由于不同语言音素包络与配音停顿差异巨大，模板匹配会出现**渐变漂移失败**。本项目只允许：**`A日 → B日` 同语言对轴**，再把产出的 `EP{B}_shift.txt` 套用到 `A台` 音轨、字幕与弹幕上。

### 偏移符号与方向约定
调用参数必须固定为 **`--src A_jp.wav --dst B_jp.wav`**（`A` 为源、`B` 为目标）：
- **`+s`（正数）**：`B日` 该段声音比 `A日` 更晚 → `A` 需**后移 `+s` 秒**（音频补静音，字幕/弹幕时间加 `s`）。
- **`-s`（负数）**：`B日` 该段声音比 `A日` 更早 → `A` 需**前移 `|s|` 秒**（音频裁剪开头 `|s|` 秒，字幕/弹幕时间减 `|s|`）。

### 标准参数基线（严禁随意调低采样率）

| 参数 | 标准值 | 原因与约束 |
| :--- | :--- | :--- |
| 中间 WAV 采样率 | **`12000 Hz`**（单声道 `pcm_s16le`） | **红线**：严禁低于 `12000 Hz`；`8000 Hz` 在 `--window 30` 下必触发 `cv2.matchTemplate` 断言崩溃 |
| `probe_interval` | `0.5s` | 兼顾匹配精度与执行耗时 |
| `--max-ts-duration` | `0.01` | 严格限制时间戳时长偏差 |
| `--max-ts-distance` | `0.01` | 严格限制相邻段距离误差 |
| `--window` | `30` | 默认搜索窗口（秒） |
| `--max-window` | `60` | 异常大偏移时的最大扩展窗口（秒） |
| 单集超时 | `timeout=900s` | 必须显式捕获 `subprocess.TimeoutExpired`，标记 `Tier C` 防挂死 |
| 运行环境 | **原生 Python 3.12 + ffmpeg** | **严禁 Docker / OrbStack**（并发下 socket 易崩溃） |

---

## 4. Phase 1 必修已知 Bug 清单（`tools/sushi-bee`）

以下 3 处遗留缺陷会导致音频成品损坏或特辑合并集严重错位，**必须在跑任何验证批前修复**：

### Bug 1：`sushibee/core/shift_applier.py` 多段音频混编损坏
- **根因**：旧实现在 `shift >= 0` 分支使用 `adelay` 并编码为 PCM WAV，而在 `shift < 0` 或尾段分支直接 `-c copy`；随后用 `ffmpeg concat -c copy` 拼入 `.mp3`/`.m4a` 容器，导致编码格式混杂、时间戳错乱与成品损坏。
- **修复规范（全段统一 WAV 流）**：
  1. 解析 `EP{B}_shift.txt` 各分段与目标时长。
  2. 对每一段统一解码为**相同采样率、相同声道数、相同位深**（如 `48000 Hz` / `stereo` / `pcm_s16le`）的临时 PCM WAV：
     - `shift >= 0`（需补静音）：用 `anullsrc` 生成精确 `shift` 秒静音 WAV 与有效段拼接（或统一滤镜图生成）。
     - `shift < 0`（需裁剪）：使用 `atrim` + `asetpts=PTS-STARTPTS` 精确裁剪到 WAV。
  3. 使用 `concat` 将全部同规格 PCM WAV 合并为一条完整 WAV。
  4. 与 `B日` 精确总时长比对：**过短则用 `anullsrc` 补尾，过长则用 `atrim` 裁尾**。
  5. **仅在最后一步做单次高质量编码**，输出 `.m4a`（AAC）或 `.mp3`。

### Bug 2：`tools/apply_shift.py` 分集 `time_offset` 探测错文件
- **根因**：处理多片合并集（如 `EP11 → [11, 12]`）时，`i > 0` 分支误探测了当前分片 `i` 的时长来累加 `time_offset`。
- **修复规范**：当 `i > 0` 时，必须探测**上一分片 `i - 1`** 的精确时长并累加到 `time_offset`（或按已拼接的目标段长度精确累计）。

### Bug 3：`sushibee/cli/main.py` 缺少 `time_offset` 透传与参数漂移
- **根因**：CLI 入口层未将 `time_offset` 正确透传给底层应用函数，且部分 CLI 参数名与既有文档/调用示例不一致。
- **修复规范**：补齐 `time_offset` 参数透传，统一 CLI help、脚本调用与本仓库文档的参数命名，并补充针对 Bug 1/2/3 的最小单元测试或回归断言。

---

## 5. Phase 1 验证方案（MacBook Pro）

修复上述 Bug 后，使用 `uv` 创建的 **Python 3.12** 虚拟环境（系统默认 `3.15.2` 无 `cv2`/`numpy`/`scipy`）跑通以下 4 类代表性样本：

| 序号 | 样本 | 验证目标 | 通过标准 |
| :--- | :--- | :--- | :--- |
| 1 | **`EP1`、`EP2`** | 常规单集基线 | `Tier A`，成品时长与 `B日` 误差 ≤ `0.5s`，无杂音/截断 |
| 2 | **`EP11 → [11, 12]`** | 特辑多片合并 | `time_offset` 接缝无跳跃/重复/丢句，时长对齐 `B日 EP11` |
| 3 | **`EP124` 或 `EP175`** | 124+ Fabre-RAW 区间 | 验证文件名正则匹配、映射表一致性及音频成品完整性 |
| 4 | **端到端综合核验** | 音画同步 + 字幕 + 弹幕 | 与网飞视频混流生成轻量核验片段（或对比波形/人声包络边界），确认听感、口型、台版字幕补全与弹幕触发帧一致 |

---

## 6. 大集数（1,000+ 集）分级质量门禁（Tier A / B / C）

| 等级 | 量化判定条件 | 自动化动作 |
| :--- | :--- | :--- |
| **`Tier A (PASS)`** | 有效率 ≥ `50%`；段间偏移合理无异常跳变；成品时长与 `B日` 误差 ≤ `0.5s`；二次确定性校验（对齐前后交叉验证 / 静音与人声包络边界检查）通过 | 标记 `verified`，上传全套产物，验盘后清理临时文件 |
| **`Tier B (WARN)`** | 有效率 `5%–50%`；或 `<5%` 但 `|shift| ≤ 0.5s`（原片本身几乎同步）；或存在大静音填充/短碎段 | 生成产物并上传，同时追加详情到 `needs_review.md` 供 MBP 抽检 |
| **`Tier C (FAIL)`** | `TimeoutExpired`（>900s）；`valid_rate < 5%` 且 `|shift| > 2s`；漂移发散（如 `-0.4 → -571`）；或 `|dur_A - dur_B| > 60s`（疑似映射错位） | **阻断上传**，写入异常队列，触发重试阶梯（扩大窗口 / 调整探针间隔 / 核查映射），仍失败则留待 MBP 人工+AI 排查 |

### 报告产物结构（轻量化，随批次同步网盘）
- **`qa_summary.json`**：每集记录 `b_ep`、`a_eps`、`tier`、`valid_rate`、`dur_a`、`dur_b`、`dur_out`、`dur_err`、`segments`、`retry_count`、`error_reason`、`uploaded_at`。
- **`needs_review.md`**：仅汇总 `Tier B` 与 `Tier C` 集号、异常指标、关键偏移段摘要及建议复查方向，便于 MacBook Pro 端高效人工/AI 抽查。

---

## 7. Phase 2 闲置 Mac mini 全自动批处理架构

### 硬约束边界
- **主机**：`192.168.3.6`，macOS arm64，`python3.12`，`ffmpeg`，`BaiduPCS-Go v4.0.2-dev`。
- **磁盘红线**：仅 **~55 GiB 剩余内盘，无外接盘**。
- **算力红线**：**不安装 Antigravity，不调用任何 LLM API**（纯确定性脚本运行）。

### SQLite 任务状态机

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> downloaded: 拉取本批轻量音轨/字幕/弹幕
    downloaded --> shifted: Sushi A日→B日 完成
    shifted --> applied: 音轨/字幕/弹幕应用完成
    applied --> verified: Tier A / Tier B 门禁通过
    applied --> retry_or_review: Tier C 失败 / 超时
    retry_or_review --> shifted: 自动重试阶梯
    retry_or_review --> needs_mbp: 重试耗尽留待 MBP
    verified --> uploaded: BaiduPCS-Go --norapid + ls -l 校验
    uploaded --> cleaned: git commit 账本后删临时文件
    cleaned --> [*]
```

### 滚动批次与防丢盘协议
1. **批次大小**：常规每批 **`5–10` 集**，严格控制本地 `work/` + 待传 `output/` 瞬时峰值 **`≤ 5 GB`**。
2. **按需提取**：不下载整段 1.4 GB MKV 视频；仅 `219–262` 与 `965–1067` 缺 `.m4a` 的集数改为单集下载 MKV → 提取 `.m4a` → **立刻删 MKV**。
3. **四步防丢盘清理闸门**：
   - ① `BaiduPCS-Go upload --norapid` 上传本批音轨/字幕/弹幕/偏移/报告；
   - ② `BaiduPCS-Go ls -l` 逐文件校验远端存在且字节大小非零匹配；
   - ③ 本地 `git commit` `output/shifts/`、`qa_summary.json`、`needs_review.md` 与进度快照；
   - ④ **上述三步全绿后**，才允许清理本批 `work/batch_xxx/` 临时输入与中间 WAV。
4. **零 AI 异常协同闭环**：Mac mini 只负责把 `Tier C` / `Tier B` 写入网盘 `/大工程 柯南/质量报告/needs_review.md`；需要排查时，由 **MacBook Pro（Antigravity）** 拉取报告与对应单集小样本修复映射或调参，再回传结果。

---

## 8. 历史实战陷阱速查表

| 陷阱 | 后果 | 强制规避方式 |
| :--- | :--- | :--- |
| 使用 Docker / OrbStack 并发 | socket 崩溃中断批处理 | 原生 macOS Python 3.12 + ffmpeg |
| WAV 降到 `8000 Hz` 加速 | `cv2.matchTemplate` 断言失败 | 最低锁死 `12000 Hz` |
| 跨语言 `A台 → B日` 对轴 | 波形漂移、全集错位 | 严格 `A日 → B日` 间接套用 |
| 直接使用萌娘百科原方向映射表 | 大量集号错配（如 `B34 ↔ A33`） | 使用反转表 `b_to_a_mapping.json` + 标题抽检 |
| `concat -c copy` 拼混合编码分段 | 输出音轨损坏、时长异常 | 全段统一 PCM WAV 后单次编码 |
| shell `cp`/`rsync` 处理大量中文名 | 引号/转义错误漏拷文件 | 统一用 Python `shutil.copy2()` |
| 不带 `--norapid` 上传或先删后传 | 秒传假成功导致永久丢盘 | `--norapid` + `ls -l` + `git commit` 后才删 |
| 系统默认 `python3`（3.15.2）运行 | 缺 `cv2`/`numpy`/`scipy` 报错 | 始终激活 `.venv`（Python 3.12） |
