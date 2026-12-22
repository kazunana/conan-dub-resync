# 柯南音频偏移复现指南

> 本文档是从零开始完整复现柯南字幕音频同步偏移计算的教程。
> 适用于在另一台机器上，拿到素材后按照此指南重新计算全部偏移值并生成B日字幕。

## 目录

1. [项目概述](#1-项目概述)
2. [环境准备](#2-环境准备)
3. [素材准备](#3-素材准备)
4. [目录结构](#4-目录结构)
5. [构建映射表](#5-构建映射表)
6. [计算偏移值](#6-计算偏移值)
7. [应用偏移到字幕](#7-应用偏移到字幕)
8. [并行加速](#8-并行加速)
9. [常见问题](#9-常见问题)
10. [产物入库](#10-产物入库)

---

## 1. 项目概述

### 原理

柯南动画有A日（海外版/B站源）和B日（日版/Netflix源）两个版本。同一集的音频内容基本一致，但存在：
- 片头/片尾长度差异（导致整体时间轴偏移）
- 广告插入位置不同（导致分段偏移）
- 少数集有BGM替换（导致匹配失败）

通过 [sushi](https://github.com/tp7/sushi) 工具比对A日和B日的音频波形，计算出每个时间段的偏移量，然后把这个偏移量应用到A日的弹幕ASS字幕上，使其与B日视频同步。

### 工作流

```
A日音频(mp3) + B日音频(m4a)
      ↓ ffmpeg → 12kHz mono WAV
      ↓ sushi 音频比对 → 偏移值(shift.txt)
      ↓ apply → 偏移后的ASS字幕
```

### 数据规模

- 总集数：1195条映射（EP1-964，含分集）
- 成功率：约90%（失败集主要是EP124-174缺口和BGM差异）
- 单集计算时间：约10-30秒
- 5路并行总时间：约75分钟

---

## 2. 环境准备

### 2.1 系统依赖

```bash
# macOS
brew install ffmpeg python@3.12

# Linux
apt install ffmpeg python3.12 python3.12-venv
```

### 2.2 克隆仓库

```bash
git clone https://your-git-host.example.com/user/sushi-bee.git
cd sushi-bee
git checkout py3-compat
```

### 2.3 创建虚拟环境

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[gui,dev]"
```

### 2.4 验证安装

```bash
sushibee --help          # CLI帮助
sushibee mapping --help  # 映射表工具
pytest tests/ -q         # 应显示286 passed
```

### 2.5 sushi.py

sushi.py 已随仓库提交（仓库根目录），无需额外获取。它是 tp7/sushi 的 Python 3 兼容版本，位于 `sushi.py`。

如需使用外部 sushi.py，设置环境变量：
```bash
export SUSHIBEE_SUSHI_SCRIPT=/path/to/sushi.py
```

---

## 3. 素材准备

### 3.1 需要的文件

| 素材 | 格式 | 数量 | 说明 |
|------|------|------|------|
| A日音频 | mp3 | ~1222个 | B站下载的海外版，文件名格式 `{集号}-第{N}话 {标题}-清晰度-编码.mp3` |
| A日字幕 | ass | ~1222个 | 弹幕字幕，文件名与音频对应 `.mp3` → `.ass` |
| B日音频 | m4a | ~964个 | 日版/Netflix源，文件名格式 `{集号}.{标题}.m4a` 或 `[Fabre-RAW] Detective Conan {集号} [NetflixJP] [1080p].m4a` |

### 3.2 A日文件命名规则

```
A日/
├── 1-第1话 云霄飞车杀人事件-HDR 真彩-HEVC.mp3
├── 1-第1话 云霄飞车杀人事件-HDR 真彩-HEVC.ass
├── 2-第2话 走投无路的名侦探-HDR 真彩-HEVC.mp3
├── 2-第2话 走投无路的名侦探-HDR 真彩-HEVC.ass
└── ...
```

关键：文件名以 `{集号}-` 开头，`.mp3` 和 `.ass` 同名。

### 3.3 B日文件命名规则

```
B日/
├── 1.云霄飞车杀人事件.m4a
├── 2.走投无路的名侦探.m4a
└── ...
```

或：
```
B日/
├── [Fabre-RAW] Detective Conan 0001 [NetflixJP] [1080p].m4a
└── ...
```

关键：文件名含集号，batch_shift.py 会用正则匹配。

---

## 4. 目录结构

按以下结构组织素材：

```
项目-柯南/
├── A日/                    # A日音频+字幕
│   ├── 1-xxx.mp3
│   ├── 1-xxx.ass
│   └── ...
├── B日/                    # B日音频（输出字幕也放这里）
│   ├── 1.xxx.m4a
│   └── ...
├── 偏移值/                  # 计算产物：偏移值文件
│   ├── EP1_shift.txt
│   └── ...
├── 中间产物/                # 临时文件（可删除）
│   └── EP{N}/
├── 映射表/                  # B日→A日集号映射
│   └── b_to_a_mapping.json
└── 工具/                    # 工具目录（可选）
    └── venv/               # sushi专用python环境
```

> ⚠️ **重要**：`偏移值/` 目录必须在计算前创建。计算完成后，**立即将偏移值目录推送到git仓库**（见第10节）。

---

## 5. 构建映射表

### 5.1 为什么需要映射表

A日和B日的集号不一一对应。例如：
- B日EP11 → A日EP[11, 12]（B日把A日的两集合并为一集）
- B日EP174 → A日EP[185, 186, 187, 188]（B日把A日的四集合并为一集）
- 大部分集是1:1，但有36个分集

### 5.2 生成映射表

映射表的逻辑是：A日集号通常比B日大（因为B日合并了一些集），需要手动或半自动建立对应关系。

```json
// b_to_a_mapping.json 格式
{
  "1": [1],
  "2": [2],
  "11": [11, 12],
  "174": [185, 186, 187, 188]
}
```

如果你有现成的映射表，直接放到 `映射表/b_to_a_mapping.json`。

如果没有，需要根据集数对照表手动创建。建议：
1. 导出A日和B日的文件列表
2. 按集号排序
3. 逐集对比标题（标题相同=同一集）
4. 标记B日集号→A日集号的对应关系

### 5.3 验证映射表

```bash
cd ~/Projects/sushi-bee
sushibee mapping --input /path/to/项目-柯南/映射表/b_to_a_mapping.json --validate
```

---

## 6. 计算偏移值

### 6.1 单集计算

```bash
cd ~/Projects/sushi-bee

# 设置项目目录
export CONAN_DIR="/path/to/项目-柯南"

# 单集计算（如EP175）
python3 tools/batch_shift.py "$CONAN_DIR" 175 175
```

输出：
```
项目目录: /path/to/项目-柯南
计算范围: EP175-EP175

已加载映射表: 1195 条
EP175: ✓ OK: 2860/2970 valid, 2 segments, shift=+1.072s (16s) [+1.072s, -3.975s]

完成: 1/1 集成功
```

偏移值文件生成在 `$CONAN_DIR/偏移值/EP175_shift.txt`：

```
# EP175 A日→B日 偏移值
# A日时长: 1477.803s, B日时长: 1453.525s
# 有效率: 2860/2970 (96.3%)
# 分段数: 1
# 格式: 起始秒 结束秒 偏移秒
0.000 1453.500 1.015
```

### 6.2 批量计算

```bash
# 计算EP175-964（B日全集）
python3 tools/batch_shift.py "$CONAN_DIR" 175 964
```

### 6.3 用sushi-bee CLI计算（替代方案）

```bash
# 单集
sushibee calc \
  --src "/path/to/A日/189-xxx.mp3" \
  --dst "/path/to/B日/175.xxx.m4a" \
  --output /path/to/偏移值/EP175_shift.txt

# 批量
sushibee calc-batch \
  --src-dir "/path/to/A日" \
  --dst-dir "/path/to/B日" \
  --output-dir "/path/to/偏移值" \
  --mapping "/path/to/b_to_a_mapping.json"
```

### 6.4 偏移值文件格式

```
# EP{B日集号} A日→B日 偏移值
# A日时长: {秒}s, B日时长: {秒}s
# 有效率: {有效}/{总} ({百分比}%)
# 分段数: {N}
# 格式: 起始秒 结束秒 偏移秒
{start} {end} {shift}
{start} {end} {shift}
...
```

- 偏移正值 = B日比A日晚（字幕时间需要+偏移）
- 偏移负值 = B日比A日早（字幕时间需要-偏移的绝对值）
- 多段 = 不同时间段有不同的偏移（如片头偏移+1s，片尾偏移-4s）

---

## 7. 应用偏移到字幕

### 7.1 单集应用

```bash
# 用sushi-bee CLI
sushibee apply \
  --input "/path/to/A日/189-xxx.ass" \
  --shift "/path/to/偏移值/EP175_shift.txt" \
  --output "/path/to/B日/175.xxx.m4a.sushi.ass"
```

### 7.2 批量应用

```bash
# 用脚本批量处理（映射表查找B日EP→A日EP→A日ASS）
python3 tools/apply_shift.py "$CONAN_DIR" 175 964
```

或用sushi-bee CLI：
```bash
sushibee apply-batch \
  --input-dir "/path/to/A日" \
  --shift-dir "/path/to/偏移值" \
  --output-dir "/path/to/B日" \
  --mapping "/path/to/b_to_a_mapping.json" \
  --file-type ass
```

### 7.3 输出命名

B日ASS命名格式：`{B日集号}.{A日标题}.m4a.sushi.ass`

例如：
```
B日/175.第189话 惨遭四次杀害的男子-720P 准高清-AVC.m4a.sushi.ass
```

### 7.4 分集处理

分集（B日1集←A日多集）的特殊处理：
1. 各A日ASS分别应用偏移
2. 第二个起的时间轴加上前面文件的累计时长
3. 合并所有Dialogue行到一个ASS

batch_shift.py 内部已自动处理分集的音频拼接（ffmpeg concat）。
apply_shift.py 内部已自动处理分集的ASS合并。

---

## 8. 并行加速

### 8.1 分片并行

将集号列表分成N份，每份一个进程并行跑：

```bash
CONAN_DIR="/path/to/项目-柯南"
PYTHON="/path/to/项目-柯南/工具/venv/bin/python3"
SCRIPT="$HOME/Projects/sushi-bee/tools/batch_shift.py"

# 生成集号列表（EP175-964，跳过EP1-123已有）
seq 175 964 > /tmp/all_eps.txt

# 分5份
split -n l/5 /tmp/all_eps.txt /tmp/conan_part_

# 5路并行
for i in 0 1 2 3 4; do
    for ep in $(cat /tmp/conan_part_a$i 2>/dev/null || cat /tmp/conan_part_$(printf "%02d" $i)); do
        $PYTHON -u "$SCRIPT" "$CONAN_DIR" "$ep" "$ep"
    done &
done
wait
echo "ALL DONE"
```

### 8.2 更简洁的并行方案

```bash
#!/bin/bash
# parallel_calc.sh — 5路并行计算偏移值
CONAN_DIR="${1:-$PWD}"
WORKERS=5

# 生成集号列表
seq 175 964 > /tmp/all_eps.txt

# 分5份
split -n l/$WORKERS /tmp/all_eps.txt /tmp/conan_part_

# 启动5个并行进程
for i in $(seq 1 $WORKERS); do
    idx=$((i - 1))
    letter=$(echo $i | tr '0-5' 'abcdef' | cut -c1)
    (
        for ep in $(cat /tmp/conan_part_*$idx 2>/dev/null); do
            python3 ~/Projects/sushi-bee/tools/batch_shift.py "$CONAN_DIR" "$ep" "$ep"
        done
    ) &
done

wait
echo "=== ALL DONE ==="

# 统计结果
ls "$CONAN_DIR/偏移值"/EP*_shift.txt | wc -l
```

### 8.3 Hermes并行

如果使用 Hermes Agent，可以直接用 terminal 工具启动多个 background 进程：

```python
# 5路并行，每路约156集
for i in range(5):
    start = 175 + i * 158
    end = min(start + 157, 964)
    # 启动 background process
    terminal(f"python3 tools/batch_shift.py {CONAN_DIR} {start} {end}", background=True)
```

---

## 9. 常见问题

### 9.1 Sushi超时

**现象**：`Sushi超时(>900s)`

**原因**：音频文件太长或sushi卡住。

**解决**：单集超时15分钟不太正常。检查：
- 音频文件是否损坏（`ffprobe` 检查时长）
- WAV 转码是否正确（应为 12kHz mono pcm_s16le）
- 磁盘 I/O 是否太慢

### 9.2 Sushi无有效匹配

**现象**：`Sushi无有效匹配 (total=5789)`

**原因**：A日和B日的BGM不同，音频波形差异太大。

**解决**：这是预期失败，约3%的集会出现。无法通过调参解决，需要手动对齐或跳过。

### 9.3 映射表找不到A日文件

**现象**：`A日文件不存在`

**原因**：映射表中的A日集号在A日目录里找不到对应文件。

**解决**：
- 检查映射表是否正确
- 检查A日文件名是否以 `{集号}-` 开头
- 用 `sushibee mapping --validate` 验证映射表

### 9.4 ffmpeg/ffprobe 未找到

```bash
# 确认安装
which ffmpeg ffprobe
# 没有就装
brew install ffmpeg  # macOS
apt install ffmpeg   # Linux
```

### 9.5 Python 依赖问题

```bash
# sushi.py 需要 numpy, scipy, opencv
pip install numpy scipy opencv-python-headless

# 验证
python3 -c "import numpy; import scipy; import cv2; print('OK')"
```

### 9.6 EP124-174 缺口

这51集在之前的计算中被遗漏（分片分配从EP175开始）。如果需要计算：
```bash
python3 tools/batch_shift.py "$CONAN_DIR" 124 174
```

---

## 10. 产物入库

> ⚠️ **最重要的一步！上次事故就是因为这步没做。**

### 10.1 计算完成后立即提交

```bash
# 在素材目录或仓库内
cd "$CONAN_DIR"
git init  # 如果还没有git仓库
git add 偏移值/
git add 映射表/b_to_a_mapping.json
git commit -m "data: 822集偏移值 + 映射表"
git remote add origin https://your-git-host.example.com/user/conan-data.git
git push -u origin main
```

### 10.2 批量计算时自动提交

修改 batch_shift.py，每完成10集自动提交：

```python
# 在process_episode成功后
if count % 10 == 0:
    subprocess.run(["git", "add", "偏移值/"])
    subprocess.run(["git", "commit", "-m", f"batch: EP{ep}"])
    subprocess.run(["git", "push"])
```

### 10.3 B日ASS字幕也入库

```bash
git add B日/*.ass
git commit -m "data: 780集B日ASS字幕"
git push
```

### 10.4 验证备份

```bash
# 确认偏移值数量
ls 偏移值/EP*_shift.txt | wc -l

# 确认B日ASS数量
ls B日/*.ass | wc -l

# 确认git状态
git status
git log --oneline | head -5
```

---

## 附录A: sushi-bee CLI 命令参考

| 命令 | 用途 | 示例 |
|------|------|------|
| `sushibee calc` | 单集计算偏移 | `sushibee calc --src A.mp3 --dst B.m4a -o shift.txt` |
| `sushibee calc-batch` | 批量计算 | `sushibee calc-batch --src-dir A日/ --dst-dir B日/ -o 偏移值/` |
| `sushibee apply` | 应用偏移到字幕 | `sushibee apply --input sub.ass --shift shift.txt -o out.ass` |
| `sushibee apply-batch` | 批量应用 | `sushibee apply-batch --input-dir A日/ --shift-dir 偏移值/ -o B日/` |
| `sushibee transcode` | 音频转WAV | `sushibee transcode --input A.mp3 -o A.wav` |
| `sushibee mapping` | 映射表工具 | `sushibee mapping --input map.json --validate` |
| `sushibee-gui` | 启动GUI | `sushibee-gui` |

## 附录B: batch_shift.py 参数说明

```bash
python3 tools/batch_shift.py <项目目录> [起始集] [结束集]
```

| 参数 | 默认值 | 说明 |
|------|--------|------|
| 项目目录 | 当前目录 | 包含A日/、B日/、映射表/的根目录 |
| 起始集 | 1 | B日集号 |
| 结束集 | 123 | B日集号 |

## 附录C: 上次计算统计

| 指标 | 数值 |
|------|------|
| 总偏移值文件 | 822 |
| 成功集 | 822 |
| 失败集 | 109（含EP124-174缺口51集+BGM差异58集）|
| 分集（多A日合并）| 17个 |
| 平均单集耗时 | 14秒 |
| 5路并行总耗时 | 75分钟 |
| 最常见的偏移值 | +1.072s |
| 最复杂的分段 | 3段（片头/正片/片尾不同偏移）|

## 附录D: 偏移值规律

柯南A日→B日的偏移值有明显的规律：
- **正偏移 ~+1.0s**：B日片头比A日长约1秒
- **负偏移 ~-3.9s**：B日片尾比A日短约4秒
- 大部分集是2段：`[+1.0s, -3.9s]`
- 少部分是3段：`[+1.0s, -3.9s, -3.9s]`
- 偏移值非常稳定，同档期的集几乎完全一致

这意味着如果sushi匹配失败，可以尝试用相邻集的偏移值作为近似。

---

*文档版本: 2026-07-17 | sushi-bee v0.2.0 | commit: py3-compat*
