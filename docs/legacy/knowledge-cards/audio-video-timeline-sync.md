---
tags:
  - vllm
  - audio-video
  - ffmpeg
  - automation
aliases:
  - 时间轴同步
  - 音视频洗版
date: 2026-07
---

# 音视频时间轴同步方案

## 需求场景

- **版本 A**：目标音频来源（需保留的配音）
- **版本 B**：参考版本（画面和时间轴与 A 一致，配音不同）
- **版本 C**：新版视频（画面为新版，配音与 B 相似，时间轴有偏移）

**目标**：计算 B→C 的时间轴偏差，套用到 A 的音频上，生成适配 C 画面的新音频 A'。

## 工作流设计（喂给 AI 助手的 Prompt）

> 你好，我需要你帮我写一个 Python 自动化脚本，结合第三方开源工具 Sushi 和 FFmpeg，完成一个复杂的音视频时间轴同步（洗版）任务。

### 第一阶段：生成探针字幕

- 读取版本 B 音频长度
- 生成密集的"假字幕文件"（Dummy ASS），每隔 1 秒一条，覆盖 B 版全长

### 第二阶段：调用 Sushi

- 以 C 版音频为基准（`--dst`），B 版音频为对比（`--src`）
- 命令：`sushi --src audio_b.wav --dst audio_c.wav --script dummy.ass -o shifted.ass`

### 第三阶段：解析偏差与生成 FFmpeg 切片命令

- 读取 `dummy.ass` 和 `shifted.ass`，对比时间戳变化
- 分析整体偏移、中途删减、中途增加
- 对 A 版音频操作：
  - 常规段落：根据偏移量提取（`atrim`）
  - 删减段落：抛弃对应 A 版音频
  - 新增段落：插入对应时长的绝对静音（Silence）
- 先切分为独立 .wav 片段，最后 `concat` 合并

## 避坑要点

- **删减段**：C 版删掉的内容，A 版对应音频也要 `atrim` 抛弃
- **新增段**：C 版多出的画面，A 版无对应配音，必须插入等长静音
- 不要写一整句超长 `ffmpeg -filter_complex`，先切片再 `concat`
