# sushi-bee 需求文档

## 项目定位

sushi-bee 是 sushi（音频同步工具）+ ffmpeg + 批量处理的 CLI 核心库及后续 GUI 工具。

**目标**：将当前柯南项目中验证过的命令行工作流（batch_shift.py + sushi.py + apply_shift.py）封装成通用的、可复用的 Python 库，并最终提供 GUI 界面。

**核心工作流**：
```
素材A(参考轨) + 素材B(目标轨) → ffmpeg转码 → sushi计算偏移值 → 套用偏移值 → 输出对齐的音频/视频/字幕
```

## 开发策略

**先 CLI 核心库，再加 GUI。**

Phase 1: CLI 核心库（当前）
Phase 2: GUI（后续）

## 功能模块

### 1. 素材输入与配对

- 支持音频文件：mp3, m4a, wav, flac, aac
- 支持视频文件：mp4, mkv, avi（自动提取音轨）
- 支持字幕文件：ass, srt, vtt
- **文件名规则设计**（批量模式关键）：
  - 通过文件名模式匹配配对（如 `EP{N}-*.mp3` ↔ `EP{N}-*.m4a`）
  - 支持正则表达式提取集号
  - 支持映射表文件（JSON: `{B集号: [A集号列表]}`）
  - 拆分集自动合并（1对多映射）

### 2. 转码（ffmpeg集成）

- 自动将输入素材转码为 sushi 可处理格式（WAV, mono, 指定采样率）
- 可选采样率：8000/12000/16000/44100（默认12000，注意8000可能导致cv2.matchTemplate错误）
- 可选声道：mono/stereo
- 转码缓存（避免重复转码，用文件hash或文件名+修改时间做key）

### 3. 偏移值计算（sushi集成）

- 调用 sushi.py 计算音频偏移值
- 可选参数：
  - probe间隔（默认0.5s）
  - 超时（默认900s）
  - src/dst 可指定
- 输出偏移值文件格式（多段）：
  ```
  # EP{N} A日→B日 偏移值
  # A日时长: 1493.077s, B日时长: 1496.571s
  # 有效率: 2965/2986 (99.3%)
  # 分段数: 3
  # 格式: 起始秒 结束秒 偏移秒
  0.000 104.500 -0.176
  105.000 1445.500 -5.098
  1446.000 1492.500 -4.889
  ```
- 显示计算进度、有效率、段数
- 偏移值文件可选保存目录
- **拆分集支持**：1个B素材对应多个A素材时，先ffmpeg concat拼接A素材再计算

### 4. 偏移值应用

- 输入音频/视频/字幕文件
- 选择偏移值文件（或目录批量选择）
- 套用偏移值调整时间轴
  - 音频/视频：时间轴偏移（ffmpeg -ss 或 -af adelay）
  - 字幕：ASS/SRT 时间轴调整（多段非线性偏移）
- 输出到指定目录
- 支持多段偏移（非线性偏移，不同时间段有不同shift值）

### 5. 批量处理

- 文件配对规则配置：
  - 文件名模式（正则匹配集号）
  - 映射表文件（JSON）
  - 手动指定配对列表
- 批量计算偏移值
- 批量应用偏移值
- **性能选项**：
  - 并发数（1-8路，默认根据CPU核数自动设置）
  - 每路超时设置
- **进度监控**：
  - 每路状态（running/idle/failed）
  - 完成数/总数
  - 成功/失败统计
  - 预估剩余时间
- 失败重试机制（可配置重试次数）

### 6. 映射表支持

- 支持加载映射表（JSON: `{B集号: [A集号列表]}`）
- 映射表方向校验（防止A→B和B→A搞反）
- 拆分集自动合并（1对多映射时concat多个A素材）
- 映射表生成辅助（从文件名提取集号配对）

## 技术架构

```
sushi-bee/
├── sushi/                  # 原始sushi（py3-compat分支）
│   ├── sushi.py
│   ├── wav.py
│   ├── subs.py
│   ├── chapters.py
│   ├── common.py
│   ├── demux.py
│   ├── keyframes.py
│   └── ...
├── sushibee/               # 主程序包
│   ├── __init__.py
│   ├── core/               # 核心业务逻辑
│   │   ├── __init__.py
│   │   ├── transcoder.py   # ffmpeg转码
│   │   ├── shift_calculator.py  # sushi调用+偏移值计算
│   │   ├── shift_applier.py # 偏移值应用
│   │   ├── batch_processor.py  # 批量处理+线程池
│   │   └── mapping.py      # 映射表加载与校验
│   ├── models/             # 数据模型
│   │   ├── __init__.py
│   │   ├── shift_result.py # 偏移值结果
│   │   ├── file_pair.py    # 文件配对
│   │   └── config.py       # 配置
│   ├── cli/                # CLI入口
│   │   ├── __init__.py
│   │   └── main.py         # argparse/click入口
│   └── utils/              # 工具
│       ├── __init__.py
│       ├── ffmpeg.py       # ffmpeg命令封装
│       ├── ass_parser.py   # ASS字幕解析与时间调整
│       ├── srt_parser.py   # SRT字幕解析与时间调整
│       └── file_naming.py  # 文件名规则匹配
├── tests/                  # 测试
│   ├── __init__.py
│   ├── test_transcoder.py
│   ├── test_shift_calculator.py
│   ├── test_shift_applier.py
│   ├── test_batch_processor.py
│   ├── test_mapping.py
│   ├── test_ass_parser.py
│   └── fixtures/           # 测试数据
│       └── ...
├── tools/                  # 参考脚本（来自柯南项目）
│   ├── batch_shift.py
│   └── apply_shift.py
├── docs/
│   └── design.md
├── pyproject.toml
├── README.md
└── LICENSE
```

## CLI 接口设计

```bash
# 单集计算偏移值
sushibee calc --src A.mp3 --dst B.m4a --output shifts/EP1_shift.txt

# 批量计算
sushibee calc-batch \
  --src-dir A日/ \
  --dst-dir B日/ \
  --mapping 映射表/b_to_a_mapping.json \
  --output-dir 偏移值/ \
  --workers 5 \
  --sample-rate 12000

# 应用偏移值（字幕）
sushibee apply --input subtitle.ass --shift shifts/EP1_shift.txt --output output/EP1.ass

# 应用偏移值（音频/视频）
sushibee apply --input audio.mp3 --shift shifts/EP1_shift.txt --output output/EP1.mp3

# 批量应用
sushibee apply-batch \
  --input-dir A日/ \
  --shift-dir 偏移值/ \
  --output-dir 输出/ \
  --mapping 映射表/b_to_a_mapping.json \
  --workers 5 \
  --type ass

# 转码
sushibee transcode --input input.m4a --output output.wav --sample-rate 12000 --channels mono

# 映射表工具
sushibee mapping --validate 映射表/b_to_a_mapping.json
sushibee mapping --reverse 映射表/a_to_b.json --output 映射表/b_to_a.json
```

## 测试计划

### 单元测试
- ffmpeg转码：各种输入格式 → WAV
- 偏移值文件解析：多段格式
- ASS时间轴调整：单段/多段偏移
- SRT时间轴调整
- 文件名规则匹配：正则提取集号
- 映射表加载与校验

### 集成测试
- 端到端流程：输入→转码→计算→应用→输出
- 拆分集处理：多A素材合并
- 批量处理：多线程并发

### 回归测试
- 柯南项目 EP1-123 作为基准数据
- 验证偏移值计算结果一致性
- 验证ASS输出正确性

## 关键技术决策

1. **Python 3.9+**，不兼容Python 2
2. **sushi.py作为子模块**，不修改原始代码（py3-compat分支除外）
3. **ffmpeg通过subprocess调用**，不依赖ffmpeg-python库
4. **ThreadPoolExecutor**做批量并行
5. **WAV采样率默认12000**（8000会导致cv2.matchTemplate错误）
6. **偏移值文件格式**：多段文本格式（如上）
7. **CLI用click库**（比argparse更友好）
