# 柯南 30 集全时代多算法对轴综合评测报告（L1 vs 算法1 Demucs M&E vs 算法2 纯DSP-DP vs 算法3 画面指纹）

> 生成时间：`2026-12-21T02:26:45.861981+00:00` | 评测样本：`30` 集（覆盖 `EP1–EP927`，含 7 部 1h 特辑 + 2 部 2h 四分集特辑）

| B日集号 | A源集号 | 标题 | L1原版(等级 / 中位 / 漂移) | 算法2 DSP-DP (耗时 / 精修后) | 算法1 Demucs M&E (耗时 / 精修后) | 算法3 画面指纹 (视觉真值误差) | 最终胜出方案 & 等级 |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: |
| EP0001 | `[1]` | 云霄飞车杀人事件 | Tier B / -148ms / +553ms | 2.5s / 24→23.976 `-4ms` (`|m|=28ms`) | 34.6s / 24→23.976 `+20ms` (`|m|=36ms`) | L1 `348.2ms` → A1 `126.1ms` / A3 `16.7ms` | **ALG2** → **Tier A** (`-4ms`) |
| EP0002 | `[2]` | 董事长千金绑架事件 | Tier B / -560ms / +334ms | 2.5s / 24→23.976 `-1ms` (`|m|=19ms`) | 623.8s / 24→23.976 `+38ms` (`|m|=38ms`) | — | **ALG2** → **Tier A** (`-1ms`) |
| EP0007 | `[7]` | 每月一件礼物恐吓事件 | Tier B / -488ms / -22ms | 2.5s / `+28ms` (`|m|=49ms`) | 27.6s / `+33ms` (`|m|=50ms`) | — | **ALG1** → **Tier A** (`+33ms`) |
| EP0011 | `[11, 12]` | 钢琴奏鸣曲《月光》杀人事件（1小时特别篇） | Tier B / +214ms / +144ms | 5.2s / `+15ms` (`|m|=41ms`) | 501.3s / `+15ms` (`|m|=47ms`) | — | **ALG2** → **Tier A** (`+15ms`) |
| EP0034 | `[35]` | 山庄绷带怪人杀人事件（上集） | Tier B / +338ms / -173ms | 2.6s / `+42ms` (`|m|=47ms`) | 70.2s / `+19ms` (`|m|=45ms`) | L1 `390.9ms` → A1 `79.2ms` / A3 `24.1ms` | **ALG2** → **Tier A** (`+42ms`) |
| EP0048 | `[49]` | 外交官杀人事件（上集） | Tier C (Corrupted/truncated B日 audio: decoded 288.6s vs header 1430.6s (48.外交官杀人事件（上集）.m4a) — needs re-extraction from Netflix MKV) | — | — | — | l1_blocked_tier_c → **Tier C** |
| EP0052 | `[53, 54]` | 雾天狗传说杀人事件（1小时特别篇） | Tier C (Corrupted/truncated B日 audio: decoded 234.6s vs header 2861.2s (52.雾天狗传说杀人事件（1小时特别篇）.m4a) — needs re-extraction from Netflix MKV) | — | — | — | l1_blocked_tier_c → **Tier C** |
| EP0076 | `[78, 79]` | 柯南VS怪盗基德（1小时特别篇） | Tier C (Corrupted/truncated B日 audio: decoded 127.3s vs header 2770.5s (76.柯南VS怪盗基德（1小时特别篇）.m4a) — needs re-extraction from Netflix MKV) | — | — | — | l1_blocked_tier_c → **Tier C** |
| EP0100 | `[106]` | 初恋情人回忆事件（上集） | Tier C (Corrupted/truncated B日 audio: decoded 75.0s vs header 1455.4s (100.初恋情人回忆事件（上集）.m4a) — needs re-extraction from Netflix MKV) | — | — | — | l1_blocked_tier_c → **Tier C** |
| EP0124 | `[131]` | 谜之狙击者杀人事件（上集） | Tier A / -151ms / -36ms | 2.5s / `+18ms` (`|m|=41ms`) | 104.0s / `+60ms` (`|m|=66ms`) | L1 `134.5ms` → A1 `77.9ms` / A3 `26.8ms` | **ALG2** → **Tier A** (`+18ms`) |
| EP0128 | `[135]` | 黑暗组织十亿元抢劫事件 | Tier A / +31ms / +48ms | 2.5s / `+15ms` (`|m|=31ms`) | 116.1s / 无需改 (MAD 22.6ms) | — | l1_baseline → **Tier A** |
| EP0174 | `[185, 186, 187, 188]` | 第二十年的杀机 | Tier A / -9ms / -159ms | 14.3s / `+44ms` (`|m|=88ms`) | 4829.8s / `+40ms` (`|m|=96ms`) | — | **ALG2** → **Tier A** (`+44ms`) |
| EP0175 | `[189]` | 惨遭四次杀害的男子 | Tier A / +76ms / -20ms | 3.1s / `+11ms` (`|m|=21ms`) | 44.9s / `+13ms` (`|m|=21ms`) | — | **ALG1** → **Tier A** (`+13ms`) |
| EP0188 | `[203]` | 生死一瞬间 | Tier B / +1ms / -4ms | 2.6s / 无需改 (MAD 33.6ms) | 916.2s / 无需改 (MAD 18.9ms) | — | l1_baseline → **Tier B** |
| EP0200 | `[215]` | 嫌疑人 · 毛利小五郎（下集） | Tier B / +78ms / -53ms | 2.5s / `+4ms` (`|m|=40ms`) | 17.5s / `+19ms` (`|m|=40ms`) | L1 `60.7ms` → A1 `38.8ms` / A3 `39.4ms` | **ALG1** → **Tier B** (`+19ms`) |
| EP0218 | `[234]` | 目暮尘封的秘密（下集） | Tier B / +32ms / +73ms | 2.6s / 无需改 (MAD 25.5ms) | 775.6s / 无需改 (MAD 35.8ms) | — | l1_baseline → **Tier B** |
| EP0286 | `[308]` | 工藤新一的纽约事件（事件篇） | Tier A / -0ms / +31ms | 2.6s / 无需改 (MAD 30.6ms) | 20.4s / 无需改 (MAD 18.0ms) | — | l1_baseline → **Tier A** |
| EP0304 | `[326, 327, 328, 329]` | 震撼的警政厅 1200万人质（2小时特别篇） | Tier A / -24ms / +86ms | 12.6s / 无需改 (MAD 41.3ms) | 46.5s / 无需改 (MAD 2.8ms) | — | l1_baseline → **Tier A** |
| EP0356 | `[386, 387]` | 怪盗基德令人惊异的空中漫步（1小时特别篇） | Tier A / +39ms / +48ms | 5.2s / 无需改 (MAD 25.8ms) | 35.0s / 无需改 (MAD 26.7ms) | — | l1_baseline → **Tier A** |
| EP0400 | `[434]` | 心存疑惑的小兰 | Tier A / -18ms / -12ms | 2.7s / 无需改 (MAD 24.9ms) | 18.8s / 无需改 (MAD 18.8ms) | — | l1_baseline → **Tier A** |
| EP0460 | `[500]` | 1年B班大作战！ | Tier A / +2ms / -67ms | 2.6s / `-1ms` (`|m|=61ms`) | 18.6s / 无需改 (MAD 3.5ms) | — | l1_baseline → **Tier A** |
| EP0500 | `[547]` | 红与黑的碰撞（遗言） | Tier A / -0ms / +205ms | 2.6s / 无需改 (MAD 25.4ms) | 21.2s / 无需改 (MAD 0.6ms) | L1 `248.7ms` → A1 `248.7ms` / A3 `17.3ms` | l1_baseline → **Tier A** |
| EP0521 | `[570, 571]` | 杀人犯，工藤新一（1小时特别版） | Tier A / +26ms / -0ms | 5.6s / 无需改 (MAD 9.4ms) | 38.5s / 无需改 (MAD 3.9ms) | — | l1_baseline → **Tier A** |
| EP0560 | `[611]` | 死亡之馆 赤壁（逝者孔明） | Tier A / +30ms / -1ms | 2.8s / 无需改 (MAD 32.6ms) | 21.0s / 无需改 (MAD 0.3ms) | — | l1_baseline → **Tier A** |
| EP0616 | `[667]` | 福尔摩斯默示录（名侦探的弟子） | Tier A / +28ms / +5ms | 2.6s / 无需改 (MAD 28.6ms) | 21.3s / 无需改 (MAD 0.9ms) | — | l1_baseline → **Tier A** |
| EP0651 | `[702, 703]` | 柯南VS平次东西侦探推理对决（1小时特别版） | Tier A / +92ms / -1ms | 5.4s / `+1ms` (`|m|=21ms`) | 39.4s / `+7ms` (`|m|=28ms`) | — | **ALG1** → **Tier A** (`+7ms`) |
| EP0704 | `[756]` | 漆黑的神秘列车（终点） | Tier A / +5ms / -6ms | 2.6s / 无需改 (MAD 3.4ms) | 20.2s / 无需改 (MAD 0.4ms) | — | l1_baseline → **Tier A** |
| EP0783 | `[836]` | 绯色的真相 | Tier A / +5ms / -2ms | 2.7s / 无需改 (MAD 3.7ms) | 21.1s / 无需改 (MAD 0.2ms) | — | l1_baseline → **Tier A** |
| EP0850 | `[905]` | 结婚申请书的密码（下集） | Tier A / -37ms / -44ms | 2.7s / 无需改 (MAD 5.5ms) | 19.1s / 无需改 (MAD 0.0ms) | — | l1_baseline → **Tier A** |
| EP0927 | `[982, 983]` | 红之校外旅行（鲜红篇）（1小时特别版） | Tier A / +1ms / +40ms | 5.5s / 无需改 (MAD 1.6ms) | 36.0s / `-0ms` (`|m|=1ms`) | — | l1_baseline → **Tier A** |

## 汇总统计

- **L1 原版分层**：Tier A `18` / Tier B `8` / Tier C `4`
- **L1+L2+L3 级联精修后**：Tier A **`23`** / Tier B `3` / Tier C `4`
- **全样本中位绝对误差 `|B台↔B日|`**：L1 原版 `43.5 ms`（均值 `114.8 ms`） → 精修后 **`33.6 ms`**（均值 **`33.9 ms`**）
