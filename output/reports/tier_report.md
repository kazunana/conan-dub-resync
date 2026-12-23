# 柯南全集三档质量分类校对总表（tier_report.md）

> 更新时间：`2026-12-23T22:20:33.125852+00:00` | 已处理 **`800`** 集： **Tier A（优）`742`** / **Tier B（建议抽检）`58`** / **Tier C（异常阻断）`0`**

## 1. Tier C — 异常阻断 / 待 MBP 排查（0 集）
_暂无_

## 2. Tier B — 已上传但建议抽检（58 集）
| B日集号 | A源 | 标题 | 状态 | 方案 | 有效率 | 回环(ms) | L1→最终直检(ms) | 备注 |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| EP0010 | `[10]` | 足球选手恐吓事件 | `cleaned` | `alg2_dsp_dp` | 38.4% | 21.8 | +44 → **+5** | valid_rate=38.4% < 50% |
| EP0013 | `[14]` | 奇怪的寻亲杀人事件 | `cleaned` | `alg2_dsp_dp` | 35.6% | 25.3 | -483 → **+0** | valid_rate=35.7% < 50% |
| EP0014 | `[15]` | 谜之讯息狙击事件 | `cleaned` | `alg2_dsp_dp` | 29.1% | 26.3 | +132 → **+26** | valid_rate=29.1% < 50% |
| EP0015 | `[16]` | 消失的尸体杀人事件 | `cleaned` | `alg2_dsp_dp` | 41.3% | 21.8 | +331 → **+2** | valid_rate=41.3% < 50% |
| EP0016 | `[17]` | 古董收藏家杀人事件 | `cleaned` | `alg2_dsp_dp` | 29.4% | 26.4 | -27 → **+2** | valid_rate=29.4% < 50% |
| EP0017 | `[18]` | 百货公司挟持事件 | `cleaned` | `alg2_dsp_dp` | 26.4% | 22.6 | +184 → **+36** | valid_rate=26.4% < 50% |
| EP0018 | `[19]` | 六月新娘杀人事件 | `cleaned` | `alg2_dsp_dp` | 28.8% | 13.0 | +121 → **+0** | valid_rate=28.8% < 50% |
| EP0019 | `[20]` | 电梯杀人事件 | `cleaned` | `alg2_dsp_dp` | 26.1% | 20.6 | +237 → **-7** | valid_rate=26.0% < 50% |
| EP0020 | `[21]` | 鬼屋杀人事件 | `cleaned` | `alg2_dsp_dp` | 23.8% | 18.8 | +33 → **-14** | valid_rate=23.8% < 50% |
| EP0021 | `[22]` | 电视剧外景队杀人事件 | `cleaned` | `alg2_dsp_dp` | 20.5% | 21.6 | +293 → **+30** | valid_rate=20.5% < 50% |
| EP0022 | `[23]` | 豪华客轮连续杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 30.0% | 26.6 | +351 → **+31** | valid_rate=30.0% < 50% |
| EP0023 | `[24]` | 豪华客轮连续杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 30.4% | 33.3 | +371 → **-11** | valid_rate=30.4% < 50% |
| EP0024 | `[25]` | 谜之美少女失忆事件 | `cleaned` | `l1_baseline` | 26.6% | 14.2 | +13 → **+13** | valid_rate=26.6% < 50% |
| EP0026 | `[27]` | 爱犬约翰杀人事件 | `cleaned` | `alg2_dsp_dp` | 100.0% | 41.3 | +84 → **+35** | round-trip median lag=41.3ms > 40ms |
| EP0049 | `[50]` | 外交官杀人事件（下集） | `cleaned` | `l1_baseline` | 97.9% | 42.4 | -13 → **-13** | round-trip median lag=42.4ms > 40ms |
| EP0120 | `[127]` | 蜂蜜鸡尾酒杀人事件 | `cleaned` | `l1_baseline` | 42.0% | 28.0 | -10 → **-10** | valid_rate=42.0% < 50% |
| EP0131 | `[141]` | 竞技场无差别胁迫事件（下集） | `cleaned` | `alg2_dsp_dp` | 45.3% | 23.7 | +81 → **+4** | valid_rate=45.3% < 50% |
| EP0134 | `[144]` | 魔术爱好者杀人事件（解决篇） | `cleaned` | `alg2_dsp_dp` | 67.2% | 20.8 | +142 → **+3** | fragmented segments (total=20, short<20s=5) |
| EP0135 | `[145]` | 消失的凶器搜查事件 | `cleaned` | `l1_baseline` | 55.5% | 10.7 | +42 → **+42** | fragmented segments (total=23, short<20s=5) |
| EP0148 | `[158]` | 有轨电车急刹车事件 | `cleaned` | `l1_baseline` | 48.5% | 19.6 | -11 → **-11** | valid_rate=48.5% < 50%; fragmented segments (total=20, short<20s=6) |
| EP0149 | `[159]` | 游乐园高空弹跳事件 | `cleaned` | `l1_baseline` | 46.7% | 10.4 | +22 → **+22** | valid_rate=46.7% < 50% |
| EP0151 | `[161]` | 汽车爆炸事件的真相（下集） | `cleaned` | `l1_baseline` | 34.0% | 19.5 | +49 → **+49** | valid_rate=34.0% < 50% |
| EP0152 | `[162]` | 谜之老人失踪事件 | `cleaned` | `alg2_dsp_dp` | 54.2% | 21.4 | +82 → **-2** | fragmented segments (total=21, short<20s=5) |
| EP0172 | `[183]` | 复活的死亡讯息（上集） | `cleaned` | `l1_baseline` | 46.7% | 27.2 | +43 → **+43** | valid_rate=46.7% < 50% |
| EP0177 | `[191]` | 与黑暗组织的再会（柯南篇） | `cleaned` | `l1_baseline` | 35.3% | 24.5 | +81 → **+81** | valid_rate=35.3% < 50% |
| EP0178 | `[192]` | 与黑暗组织的再会（解决篇） | `cleaned` | `l1_baseline` | 40.2% | 15.8 | +40 → **+40** | valid_rate=40.2% < 50% |
| EP0188 | `[203]` | 生死一瞬间 | `cleaned` | `l1_baseline` | 29.4% | 18.9 | +1 → **+1** | valid_rate=29.4% < 50% |
| EP0199 | `[214]` | 嫌疑人 · 毛利小五郎（上集） | `cleaned` | `alg2_dsp_dp` | 41.6% | 38.8 | -72 → **+3** | valid_rate=41.6% < 50% |
| EP0200 | `[215]` | 嫌疑人 · 毛利小五郎（下集） | `cleaned` | `alg2_dsp_dp` | 98.0% | 46.9 | +78 → **+4** | round-trip median lag=46.9ms > 40ms |
| EP0203 | `[218]` | 黑色伊卡洛斯之翼（上集） | `cleaned` | `l1_baseline` | 49.3% | 30.9 | +52 → **+52** | valid_rate=49.3% < 50% |
| EP0204 | `[219]` | 黑色伊卡洛斯之翼（下集） | `cleaned` | `alg2_dsp_dp` | 97.3% | 54.7 | -95 → **-0** | round-trip median lag=54.7ms > 40ms |
| EP0207 | `[222]` | 无与伦比的名推理 | `cleaned` | `l1_baseline` | 43.7% | 52.3 | -25 → **-25** | valid_rate=43.7% < 50%; round-trip median lag=52.3ms > 40ms |
| EP0218 | `[234]` | 目暮尘封的秘密（下集） | `cleaned` | `l1_baseline` | 47.0% | 29.7 | +32 → **+32** | valid_rate=47.0% < 50% |
| EP0224 | `[243]` | 人鱼失踪记（解决篇） | `cleaned` | `l1_baseline` | 40.8% | 24.1 | +13 → **+13** | valid_rate=40.8% < 50% |
| EP0227 | `[246]` | 格斗游戏的陷阱（下集） | `cleaned` | `alg2_dsp_dp` | 30.2% | 18.6 | +76 → **+22** | valid_rate=30.2% < 50% |
| EP0228 | `[247]` | 暗藏杀机的陶艺教室（上集） | `cleaned` | `l1_baseline` | 63.8% | 54.2 | +46 → **+46** | round-trip median lag=54.2ms > 40ms |
| EP0229 | `[248]` | 暗藏杀机的陶艺教室（下集） | `cleaned` | `l1_baseline` | 97.3% | 47.7 | +46 → **+46** | round-trip median lag=47.7ms > 40ms |
| EP0230 | `[249]` | 神秘乘客（上集） | `cleaned` | `alg2_dsp_dp` | 54.4% | 44.5 | +67 → **+2** | round-trip median lag=44.5ms > 40ms |
| EP0232 | `[251]` | 公寓坠落事件 | `cleaned` | `alg2_dsp_dp` | 56.2% | 45.3 | +26 → **+7** | round-trip median lag=45.3ms > 40ms |
| EP0233 | `[252]` | 未消失的证据（上集） | `cleaned` | `alg2_dsp_dp` | 59.5% | 42.8 | -1035 → **-3** | round-trip median lag=42.8ms > 40ms |
| EP0235 | `[254]` | 地下酒窖密室 | `cleaned` | `alg2_dsp_dp` | 37.5% | 64.0 | +80 → **-22** | valid_rate=37.5% < 50%; round-trip median lag=64.0ms > 40ms |
| EP0236 | `[255]` | 南纪白滨推理之旅（上集） | `cleaned` | `alg2_dsp_dp` | 68.1% | 40.3 | +68 → **+8** | round-trip median lag=40.3ms > 40ms |
| EP0237 | `[256]` | 南纪白滨推理之旅（下集） | `cleaned` | `l1_baseline` | 73.1% | 41.0 | +46 → **+46** | round-trip median lag=41.0ms > 40ms |
| EP0239 | `[258]` | 大阪“3K”事件（下集） | `cleaned` | `l1_baseline` | 74.2% | 48.8 | +39 → **+39** | round-trip median lag=48.8ms > 40ms |
| EP0240 | `[259]` | 新干线护送事件（上集） | `cleaned` | `l1_baseline` | 48.9% | 43.8 | +47 → **+47** | valid_rate=48.8% < 50%; round-trip median lag=43.8ms > 40ms |
| EP0243 | `[262]` | 毛利小五郎的冒充者（上集） | `cleaned` | `l1_baseline` | 82.7% | 41.6 | -4 → **-4** | round-trip median lag=41.6ms > 40ms |
| EP0246 | `[265]` | 网中谜（上集） | `cleaned` | `l1_baseline` | 37.7% | 30.2 | +43 → **+43** | valid_rate=37.7% < 50% |
| EP0249 | `[268]` | 偶像们的秘密（上集） | `cleaned` | `l1_baseline` | 25.8% | 52.3 | -9 → **-9** | valid_rate=25.8% < 50%; round-trip median lag=52.3ms > 40ms |
| EP0250 | `[269]` | 偶像们的秘密（下集） | `cleaned` | `l1_baseline` | 74.0% | 46.3 | +68 → **+68** | round-trip median lag=46.3ms > 40ms |
| EP0251 | `[270]` | OK牧场的悲剧 | `cleaned` | `alg2_dsp_dp` | 80.5% | 40.8 | +190 → **+6** | round-trip median lag=40.8ms > 40ms |
| EP0254 | `[273]` | 总局刑警恋爱物语4（下集） | `cleaned` | `alg2_dsp_dp` | 42.3% | 35.2 | +15 → **+1** | valid_rate=42.3% < 50% |
| EP0255 | `[274]` | 松江玉造连句大战14回合（上集） | `cleaned` | `l1_baseline` | 40.7% | 52.0 | +27 → **+27** | valid_rate=40.7% < 50%; round-trip median lag=52.0ms > 40ms |
| EP0260 | `[279]` | 摇晃的餐厅 | `cleaned` | `l1_baseline` | 49.7% | 0.7 | +17 → **+17** | valid_rate=49.7% < 50% |
| EP0437 | `[475]` | 上户彩与新一 四年前的约定 | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +208 → **+208** | direct B台↔B日 acoustic lag=+208ms (possible A台 vs A日 source offset!); direct B台↔B日 drift=+253ms across episode |
| EP0489 | `[534, 535]` | 法庭的对决Ⅲ检察官是目击者（1小时特别版） | `cleaned` | `l1_baseline` | 89.5% | 1.7 | +36 → **+36** | /dur_A - dur_B/ = 351.7s > 350s (verified OP/ED cut: valid=89.5%, rt=1.7ms); shift span=367.6s > 345s (verified cut: valid=89.5%, rt=1.7ms) |
| EP0602 | `[653]` | 隐藏在网球场的恶魔 | `cleaned` | `alg2_dsp_dp` | 94.8% | 0.1 | +66 → **-1** | /dur_A - dur_B/ = 61.2s > 60s (verified OP/ED cut: valid=94.8%, rt=0.1ms) |
| EP0642 | `[693]` | 纸牌游戏千钧一发（上集） | `cleaned` | `l1_baseline` | 93.3% | 0.2 | +24 → **+24** | /dur_A - dur_B/ = 102.4s > 60s (verified OP/ED cut: valid=93.3%, rt=0.2ms) |
| EP0724 | `[776]` | 怪盗基德、赤面人鱼（上集） | `cleaned` | `l1_baseline` | 91.1% | 0.8 | +2 → **+2** | /dur_A - dur_B/ = 149.5s > 60s (verified OP/ED cut: valid=91.1%, rt=0.8ms) |

## 3. Tier A — 自动达标（742 集）
| B日集号 | A源 | 标题 | 状态 | 方案 | 有效率 | 回环(ms) | L1→最终直检(ms) | 备注 |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| EP0001 | `[1]` | 云霄飞车杀人事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 99.6% | 0.0 | -120 → **-4** | All deterministic & acoustic sync gates passed |
| EP0002 | `[2]` | 董事长千金绑架事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 99.6% | 0.3 | -560 → **-1** | All deterministic & acoustic sync gates passed |
| EP0003 | `[3]` | 偶像密室杀人事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 99.5% | 0.2 | -495 → **-10** | All deterministic & acoustic sync gates passed |
| EP0004 | `[4]` | 大都会暗号地图事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 100.0% | 0.3 | -490 → **-2** | All deterministic & acoustic sync gates passed |
| EP0005 | `[5]` | 新干线大爆破事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 99.7% | 0.0 | -151 → **-7** | All deterministic & acoustic sync gates passed |
| EP0006 | `[6]` | 情人节杀人事件 | `cleaned` | `alg2_dsp_dp (24→23.976)` | 100.0% | 0.0 | -240 → **-9** | All deterministic & acoustic sync gates passed |
| EP0007 | `[7]` | 每月一件礼物恐吓事件 | `cleaned` | `alg2_dsp_dp` | 93.8% | 32.3 | -488 → **+28** | All deterministic & acoustic sync gates passed |
| EP0008 | `[8]` | 美术馆杀人事件 | `cleaned` | `alg2_dsp_dp` | 96.6% | 25.8 | -404 → **+2** | All deterministic & acoustic sync gates passed |
| EP0009 | `[9]` | “天下一”夜祭杀人事件 | `cleaned` | `alg2_dsp_dp` | 98.2% | 29.4 | +93 → **+55** | All deterministic & acoustic sync gates passed |
| EP0011 | `[11, 12]` | 钢琴奏鸣曲《月光》杀人事件（1小时特别篇） | `cleaned` | `alg2_dsp_dp` | 83.8% | 32.8 | +214 → **+15** | All deterministic & acoustic sync gates passed |
| EP0012 | `[13]` | 步美被绑架事件 | `cleaned` | `alg2_dsp_dp` | 81.8% | 28.1 | +94 → **+23** | All deterministic & acoustic sync gates passed |
| EP0025 | `[26]` | 虚假赎金绑架事件 | `cleaned` | `alg2_dsp_dp` | 98.6% | 30.6 | -12 → **+3** | All deterministic & acoustic sync gates passed |
| EP0027 | `[28]` | 小五郎同学会杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 98.0% | 30.7 | +351 → **+66** | All deterministic & acoustic sync gates passed |
| EP0028 | `[29]` | 小五郎同学会杀人事件（下集） | `cleaned` | `l1_baseline` | 89.9% | 21.0 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0029 | `[30]` | 电脑杀人事件 | `cleaned` | `alg2_dsp_dp` | 80.2% | 29.0 | +506 → **+33** | All deterministic & acoustic sync gates passed |
| EP0030 | `[31]` | 不在场证明杀人事件 | `cleaned` | `l1_baseline` | 80.5% | 20.6 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0031 | `[32]` | 电视台杀人事件 | `cleaned` | `l1_baseline` | 77.1% | 17.0 | +18 → **+18** | All deterministic & acoustic sync gates passed |
| EP0032 | `[33]` | 咖啡店杀人事件 | `cleaned` | `alg2_dsp_dp` | 85.5% | 28.0 | +161 → **+22** | All deterministic & acoustic sync gates passed |
| EP0033 | `[34]` | 侦探团求生事件 | `cleaned` | `alg2_dsp_dp` | 65.3% | 30.8 | +100 → **+17** | All deterministic & acoustic sync gates passed |
| EP0034 | `[35]` | 山庄绷带怪人杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 71.4% | 31.3 | +338 → **+42** | All deterministic & acoustic sync gates passed |
| EP0035 | `[36]` | 山庄绷带怪人杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 81.6% | 26.5 | +275 → **-7** | All deterministic & acoustic sync gates passed |
| EP0036 | `[37]` | 周一晚上七点半杀人事件 | `cleaned` | `alg2_dsp_dp` | 75.7% | 21.8 | +171 → **+25** | All deterministic & acoustic sync gates passed |
| EP0037 | `[38]` | 仙人掌花杀人事件 | `cleaned` | `alg2_dsp_dp` | 69.8% | 30.0 | +311 → **+34** | All deterministic & acoustic sync gates passed |
| EP0038 | `[39]` | 赤鬼村火祭杀人事件 | `cleaned` | `alg2_dsp_dp` | 72.5% | 30.9 | -103 → **-1** | All deterministic & acoustic sync gates passed |
| EP0039 | `[40]` | 企业家千金杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 76.3% | 33.5 | -280 → **-1** | All deterministic & acoustic sync gates passed |
| EP0040 | `[41]` | 企业家千金杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 90.7% | 16.0 | +66 → **+15** | All deterministic & acoustic sync gates passed |
| EP0041 | `[42]` | 优胜锦旗被割事件 | `cleaned` | `l1_baseline` | 74.3% | 33.1 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0042 | `[43]` | 卡拉OK杀人事件 | `cleaned` | `alg2_dsp_dp` | 79.0% | 27.9 | -15 → **-22** | All deterministic & acoustic sync gates passed |
| EP0043 | `[44]` | 江户川柯南诱拐事件 | `cleaned` | `l1_baseline` | 82.9% | 31.6 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0044 | `[45]` | 堀田三兄妹杀人事件 | `cleaned` | `l1_baseline` | 77.0% | 27.2 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0045 | `[46]` | 敷面膜杀人事件 | `cleaned` | `alg2_dsp_dp` | 82.7% | 30.2 | -105 → **+7** | All deterministic & acoustic sync gates passed |
| EP0046 | `[47]` | 雪山山庄杀人事件 | `cleaned` | `l1_baseline` | 83.5% | 35.2 | -9 → **-9** | All deterministic & acoustic sync gates passed |
| EP0047 | `[48]` | 体育俱乐部杀人事件 | `cleaned` | `l1_baseline` | 79.9% | 30.2 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0048 | `[49]` | 外交官杀人事件（上集） | `cleaned` | `l1_baseline` | 81.9% | 30.6 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0050 | `[51]` | 图书馆杀人事件 | `cleaned` | `l1_baseline` | 75.4% | 23.5 | -43 → **-43** | All deterministic & acoustic sync gates passed |
| EP0051 | `[52]` | 高尔夫练习场杀人事件 | `cleaned` | `alg2_dsp_dp` | 85.2% | 33.3 | -112 → **+17** | All deterministic & acoustic sync gates passed |
| EP0052 | `[53, 54]` | 雾天狗传说杀人事件（1小时特别篇） | `cleaned` | `l1_baseline` | 82.8% | 26.5 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0053 | `[55]` | 谜之凶器杀人事件 | `cleaned` | `alg2_dsp_dp` | 85.9% | 32.6 | -111 → **+3** | All deterministic & acoustic sync gates passed |
| EP0054 | `[56]` | 电玩公司杀人事件 | `cleaned` | `l1_baseline` | 89.7% | 30.8 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0055 | `[57]` | 列车诡计杀人事件 | `cleaned` | `l1_baseline` | 88.6% | 30.9 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0056 | `[58]` | 清洁公司杀人事件 | `cleaned` | `l1_baseline` | 80.8% | 28.0 | +18 → **+18** | All deterministic & acoustic sync gates passed |
| EP0057 | `[59]` | 福尔摩斯迷杀人事件（上集） | `cleaned` | `l1_baseline` | 88.1% | 30.2 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0058 | `[60]` | 福尔摩斯迷杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 88.0% | 28.0 | +268 → **+17** | All deterministic & acoustic sync gates passed |
| EP0059 | `[61]` | 第一次跑腿杀人事件 | `cleaned` | `l1_baseline` | 76.9% | 30.1 | +17 → **+17** | All deterministic & acoustic sync gates passed |
| EP0060 | `[62]` | 插画画家杀人事件 | `cleaned` | `l1_baseline` | 77.0% | 26.7 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0061 | `[63]` | 幽灵船杀人事件（上集） | `cleaned` | `l1_baseline` | 80.4% | 24.9 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0062 | `[64]` | 幽灵船杀人事件（下集） | `cleaned` | `l1_baseline` | 84.1% | 33.2 | -28 → **-28** | All deterministic & acoustic sync gates passed |
| EP0063 | `[65]` | 大怪兽哥梅拉杀人事件 | `cleaned` | `l1_baseline` | 82.6% | 32.4 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0064 | `[66]` | 第三个指纹杀人事件 | `cleaned` | `alg2_dsp_dp` | 80.5% | 27.2 | -244 → **-5** | All deterministic & acoustic sync gates passed |
| EP0065 | `[67]` | 螃蟹与鲸鱼绑架事件 | `cleaned` | `l1_baseline` | 70.5% | 33.1 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0066 | `[68]` | 夜路杀人事件 | `cleaned` | `l1_baseline` | 68.6% | 26.1 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0067 | `[69]` | 舞台女演员杀人事件 | `cleaned` | `l1_baseline` | 76.2% | 31.7 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0068 | `[70]` | 暗夜男爵杀人事件（事件篇） | `cleaned` | `l1_baseline` | 88.6% | 30.3 | +49 → **+49** | All deterministic & acoustic sync gates passed |
| EP0069 | `[71]` | 暗夜男爵杀人事件（疑惑篇） | `cleaned` | `alg2_dsp_dp` | 87.6% | 33.9 | +94 → **+22** | All deterministic & acoustic sync gates passed |
| EP0070 | `[72]` | 暗夜男爵杀人事件（解决篇） | `cleaned` | `l1_baseline` | 94.5% | 29.4 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0071 | `[73]` | 米花之狼杀人事件 | `cleaned` | `l1_baseline` | 74.4% | 28.1 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0072 | `[74]` | 三胞胎别墅杀人事件 | `cleaned` | `alg2_dsp_dp` | 85.2% | 35.8 | -6 → **+11** | All deterministic & acoustic sync gates passed |
| EP0073 | `[75]` | 少年侦探团遇难事件 | `cleaned` | `l1_baseline` | 65.7% | 26.7 | -18 → **-18** | All deterministic & acoustic sync gates passed |
| EP0074 | `[76]` | 死神阵内杀人事件 | `cleaned` | `l1_baseline` | 83.6% | 31.3 | +34 → **+34** | All deterministic & acoustic sync gates passed |
| EP0075 | `[77]` | 金融公司社长杀人事件 | `cleaned` | `l1_baseline` | 86.3% | 34.8 | -46 → **-46** | All deterministic & acoustic sync gates passed |
| EP0076 | `[78, 79]` | 柯南VS怪盗基德（1小时特别篇） | `cleaned` | `alg2_dsp_dp` | 83.0% | 30.8 | +5 → **+1** | All deterministic & acoustic sync gates passed |
| EP0077 | `[80]` | 名门连续惨死事件（上集） | `cleaned` | `alg2_dsp_dp` | 91.5% | 19.9 | +85 → **+33** | All deterministic & acoustic sync gates passed |
| EP0078 | `[81]` | 名门连续惨死事件（下集） | `cleaned` | `alg2_dsp_dp` | 92.7% | 36.1 | +93 → **+34** | All deterministic & acoustic sync gates passed |
| EP0079 | `[82]` | 银行强盗杀人事件 | `cleaned` | `l1_baseline` | 68.0% | 27.1 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0080 | `[83]` | 流浪画家杀人事件 | `cleaned` | `alg2_dsp_dp` | 86.7% | 29.5 | +43 → **+9** | All deterministic & acoustic sync gates passed |
| EP0081 | `[84]` | 当红艺人绑架事件（上集） | `cleaned` | `alg2_dsp_dp` | 69.7% | 28.2 | +91 → **+19** | All deterministic & acoustic sync gates passed |
| EP0082 | `[85]` | 当红艺人绑架事件（下集） | `cleaned` | `alg2_dsp_dp` | 83.9% | 18.6 | +144 → **-2** | All deterministic & acoustic sync gates passed |
| EP0083 | `[86]` | 综合医院杀人事件 | `cleaned` | `alg2_dsp_dp` | 80.0% | 28.2 | +70 → **+1** | All deterministic & acoustic sync gates passed |
| EP0084 | `[87]` | 滑雪别墅杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 82.2% | 30.1 | +184 → **+4** | All deterministic & acoustic sync gates passed |
| EP0085 | `[88]` | 滑雪别墅杀人事件（下集） | `cleaned` | `l1_baseline` | 83.6% | 30.2 | +43 → **+43** | All deterministic & acoustic sync gates passed |
| EP0086 | `[89]` | 绑架现场确定事件 | `cleaned` | `l1_baseline` | 69.9% | 22.8 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0087 | `[90]` | 白鹤报恩杀人事件 | `cleaned` | `alg2_dsp_dp` | 80.7% | 29.6 | +9 → **+27** | All deterministic & acoustic sync gates passed |
| EP0088 | `[91]` | 德休拉别墅杀人事件（上集） | `cleaned` | `l1_baseline` | 74.1% | 29.0 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0089 | `[92]` | 德休拉别墅杀人事件（下集） | `cleaned` | `l1_baseline` | 81.7% | 29.9 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0090 | `[93]` | 花香杀人事件 | `cleaned` | `alg2_dsp_dp` | 68.4% | 25.8 | +336 → **+18** | All deterministic & acoustic sync gates passed |
| EP0091 | `[94]` | 抢劫犯住院事件 | `cleaned` | `l1_baseline` | 65.8% | 11.8 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0092 | `[95]` | 恐怖登山杀人事件（上集） | `cleaned` | `l1_baseline` | 75.8% | 27.8 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0093 | `[96]` | 恐怖登山杀人事件（下集） | `cleaned` | `l1_baseline` | 77.9% | 30.8 | -5 → **-5** | All deterministic & acoustic sync gates passed |
| EP0094 | `[97]` | 雪女传说杀人事件 | `cleaned` | `l1_baseline` | 72.3% | 29.2 | -29 → **-29** | All deterministic & acoustic sync gates passed |
| EP0095 | `[98]` | 小五郎约会杀人事件 | `cleaned` | `l1_baseline` | 85.1% | 25.4 | -48 → **-48** | All deterministic & acoustic sync gates passed |
| EP0096 | `[99, 100, 101, 102]` | 走投无路的名侦探！连续两大杀人事件（2小时特别版） | `cleaned` | `alg2_dsp_dp` | 87.5% | 0.9 | +6 → **+9** | All deterministic & acoustic sync gates passed |
| EP0097 | `[103]` | 离别美酒杀人事件 | `cleaned` | `alg2_dsp_dp` | 58.7% | 25.8 | +22 → **-4** | All deterministic & acoustic sync gates passed |
| EP0098 | `[104]` | 名陶艺家杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 68.6% | 30.2 | +66 → **-3** | All deterministic & acoustic sync gates passed |
| EP0099 | `[105]` | 名陶艺家杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 85.0% | 27.5 | +222 → **+12** | All deterministic & acoustic sync gates passed |
| EP0100 | `[106]` | 初恋情人回忆事件（上集） | `cleaned` | `alg2_dsp_dp` | 80.0% | 29.6 | +39 → **+45** | All deterministic & acoustic sync gates passed |
| EP0101 | `[107]` | 初恋情人回忆事件（下集） | `cleaned` | `l1_baseline` | 84.8% | 26.6 | +40 → **+40** | All deterministic & acoustic sync gates passed |
| EP0102 | `[108]` | 时代剧演员杀人事件（上集） | `cleaned` | `l1_baseline` | 86.2% | 33.8 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0103 | `[109]` | 时代剧演员杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 57.8% | 23.6 | -205 → **+6** | All deterministic & acoustic sync gates passed |
| EP0104 | `[110]` | 盗贼团谜之别墅事件（上集） | `cleaned` | `l1_baseline` | 76.2% | 25.6 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0105 | `[111]` | 盗贼团谜之别墅事件（下集） | `cleaned` | `alg2_dsp_dp` | 58.6% | 27.2 | +108 → **+9** | All deterministic & acoustic sync gates passed |
| EP0106 | `[112]` | 独家照片杀人事件 | `cleaned` | `alg2_dsp_dp` | 75.6% | 26.3 | +125 → **+18** | All deterministic & acoustic sync gates passed |
| EP0107 | `[113]` | 鼹鼠星人谜之事件（上集） | `cleaned` | `l1_baseline` | 84.2% | 30.8 | -22 → **-22** | All deterministic & acoustic sync gates passed |
| EP0108 | `[114]` | 鼹鼠星人谜之事件（下集） | `cleaned` | `l1_baseline` | 83.8% | 27.6 | -19 → **-19** | All deterministic & acoustic sync gates passed |
| EP0109 | `[115]` | 侦探队大追踪事件 | `cleaned` | `l1_baseline` | 78.4% | 28.7 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0110 | `[116]` | 烹饪教室杀人事件（上集） | `cleaned` | `l1_baseline` | 79.7% | 27.5 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0111 | `[117]` | 烹饪教室杀人事件（下集） | `cleaned` | `l1_baseline` | 89.0% | 25.7 | +18 → **+18** | All deterministic & acoustic sync gates passed |
| EP0112 | `[118]` | 帝丹小学七大不可思议事件 | `cleaned` | `alg2_dsp_dp` | 79.2% | 30.9 | -269 → **+26** | All deterministic & acoustic sync gates passed |
| EP0113 | `[119]` | 白色沙滩杀人事件 | `cleaned` | `l1_baseline` | 76.8% | 28.3 | +25 → **+25** | All deterministic & acoustic sync gates passed |
| EP0114 | `[120]` | 有氧潜水杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 84.3% | 27.5 | +132 → **+7** | All deterministic & acoustic sync gates passed |
| EP0115 | `[121]` | 有氧潜水杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 82.9% | 32.6 | -79 → **+22** | All deterministic & acoustic sync gates passed |
| EP0116 | `[122]` | 推理作家失踪事件（上集） | `cleaned` | `l1_baseline` | 82.2% | 32.1 | +37 → **+37** | All deterministic & acoustic sync gates passed |
| EP0117 | `[123]` | 推理作家失踪事件（下集） | `cleaned` | `l1_baseline` | 80.3% | 30.5 | +56 → **+56** | All deterministic & acoustic sync gates passed |
| EP0118 | `[124, 125]` | 浪花连续杀人事件（1小时特别篇） | `cleaned` | `l1_baseline` | 64.9% | 28.0 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0119 | `[126]` | 假面超人杀人事件 | `cleaned` | `l1_baseline` | 81.6% | 25.2 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0121 | `[128]` | 浴室密室事件（上集） | `cleaned` | `l1_baseline` | 74.4% | 29.7 | +80 → **+80** | All deterministic & acoustic sync gates passed |
| EP0122 | `[129]` | 浴室密室事件（下集） | `cleaned` | `l1_baseline` | 78.3% | 34.4 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0123 | `[130]` | 天气预报小姐绑架事件 | `cleaned` | `l1_baseline` | 76.7% | 33.1 | -35 → **-35** | All deterministic & acoustic sync gates passed |
| EP0124 | `[131]` | 谜之狙击者杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 72.4% | 30.8 | -151 → **+18** | All deterministic & acoustic sync gates passed |
| EP0125 | `[132]` | 谜之狙击者杀人事件（下集） | `cleaned` | `l1_baseline` | 71.8% | 34.5 | +17 → **+17** | All deterministic & acoustic sync gates passed |
| EP0126 | `[133]` | 旅行戏团杀人事件（上集） | `cleaned` | `l1_baseline` | 77.7% | 28.8 | +45 → **+45** | All deterministic & acoustic sync gates passed |
| EP0127 | `[134]` | 旅行戏团杀人事件（下集） | `cleaned` | `l1_baseline` | 62.9% | 26.2 | -16 → **-16** | All deterministic & acoustic sync gates passed |
| EP0128 | `[135]` | 黑暗组织十亿元抢劫事件 | `cleaned` | `l1_baseline` | 57.0% | 31.4 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0129 | `[136, 137, 138, 139]` | 来自黑暗组织的女子 | `cleaned` | `alg2_dsp_dp` | 70.7% | 28.8 | +88 → **+22** | All deterministic & acoustic sync gates passed |
| EP0130 | `[140]` | 竞技场无差别胁迫事件（上集） | `cleaned` | `alg2_dsp_dp` | 64.5% | 24.8 | +154 → **-2** | All deterministic & acoustic sync gates passed |
| EP0132 | `[142]` | 魔术爱好者杀人事件（事件篇） | `cleaned` | `alg2_dsp_dp` | 98.0% | 35.7 | -7 → **+5** | All deterministic & acoustic sync gates passed |
| EP0133 | `[143]` | 魔术爱好者杀人事件（疑惑篇） | `cleaned` | `alg2_dsp_dp` | 54.3% | 27.8 | +123 → **+1** | All deterministic & acoustic sync gates passed |
| EP0136 | `[146]` | 蓝色古堡探索事件（上集） | `cleaned` | `alg2_dsp_dp` | 81.1% | 33.3 | +150 → **+5** | All deterministic & acoustic sync gates passed |
| EP0137 | `[147]` | 蓝色古堡探索事件（下集） | `cleaned` | `alg2_dsp_dp` | 73.0% | 29.8 | +135 → **+29** | All deterministic & acoustic sync gates passed |
| EP0138 | `[148]` | 最终上映杀人事件（上集） | `cleaned` | `alg2_dsp_dp` | 71.6% | 23.6 | +143 → **-4** | All deterministic & acoustic sync gates passed |
| EP0139 | `[149]` | 最终上映杀人事件（下集） | `cleaned` | `alg2_dsp_dp` | 68.4% | 30.7 | +73 → **-6** | All deterministic & acoustic sync gates passed |
| EP0140 | `[150]` | SOS！来自步美的讯息 | `cleaned` | `alg2_dsp_dp` | 56.5% | 30.3 | +94 → **+1** | All deterministic & acoustic sync gates passed |
| EP0141 | `[151]` | 结婚前夜密室事件（上集） | `cleaned` | `l1_baseline` | 80.9% | 32.2 | +77 → **+77** | All deterministic & acoustic sync gates passed |
| EP0142 | `[152]` | 结婚前夜密室事件（下集） | `cleaned` | `alg2_dsp_dp` | 80.0% | 29.8 | +123 → **+9** | All deterministic & acoustic sync gates passed |
| EP0143 | `[153]` | 疑惑的天体观测 | `cleaned` | `alg2_dsp_dp` | 74.2% | 28.8 | +152 → **+26** | All deterministic & acoustic sync gates passed |
| EP0144 | `[154]` | 上野出发的北斗星三号（上集） | `cleaned` | `alg2_dsp_dp` | 83.6% | 30.2 | +86 → **-7** | All deterministic & acoustic sync gates passed |
| EP0145 | `[155]` | 上野出发的北斗星三号（下集） | `cleaned` | `alg2_dsp_dp` | 85.5% | 28.5 | +111 → **-8** | All deterministic & acoustic sync gates passed |
| EP0146 | `[156]` | 总局刑警恋爱物语（上集） | `cleaned` | `alg2_dsp_dp` | 77.4% | 29.2 | +160 → **+37** | All deterministic & acoustic sync gates passed |
| EP0147 | `[157]` | 总局刑警恋爱物语（下集） | `cleaned` | `alg2_dsp_dp` | 80.8% | 28.0 | +91 → **-25** | All deterministic & acoustic sync gates passed |
| EP0150 | `[160]` | 汽车爆炸事件的真相（上集） | `cleaned` | `l1_baseline` | 75.2% | 26.6 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0153 | `[163]` | 园子的危险夏日物语（上集） | `cleaned` | `alg2_dsp_dp` | 58.3% | 23.2 | +110 → **+15** | All deterministic & acoustic sync gates passed |
| EP0154 | `[164]` | 园子的危险夏日物语（下集） | `cleaned` | `l1_baseline` | 65.2% | 24.5 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0155 | `[165]` | 水中钥密室事件 | `cleaned` | `alg2_dsp_dp` | 72.6% | 32.2 | +10 → **+33** | All deterministic & acoustic sync gates passed |
| EP0156 | `[166]` | 总局刑警恋爱物语2（上集） | `cleaned` | `alg2_dsp_dp` | 72.8% | 25.4 | +22 → **+1** | All deterministic & acoustic sync gates passed |
| EP0157 | `[167]` | 总局刑警恋爱物语2（下集） | `cleaned` | `l1_baseline` | 60.5% | 16.1 | +85 → **+85** | All deterministic & acoustic sync gates passed |
| EP0158 | `[168]` | 沉默的环状线 | `cleaned` | `alg2_dsp_dp` | 65.5% | 27.2 | +96 → **+12** | All deterministic & acoustic sync gates passed |
| EP0159 | `[169]` | 诡异的五重塔传说（上集） | `cleaned` | `alg2_dsp_dp` | 63.1% | 19.0 | +36 → **+11** | All deterministic & acoustic sync gates passed |
| EP0160 | `[170]` | 诡异的五重塔传说（下集） | `cleaned` | `l1_baseline` | 60.4% | 20.6 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0161 | `[171]` | 流水亭流淌的杀机 | `cleaned` | `alg2_dsp_dp` | 74.7% | 21.2 | +245 → **+12** | All deterministic & acoustic sync gates passed |
| EP0162 | `[172, 173]` | 飞天密室 | `cleaned` | `alg2_dsp_dp` | 72.5% | 21.8 | +51 → **+0** | All deterministic & acoustic sync gates passed |
| EP0163 | `[174]` | 月亮、星星、太阳的秘密（上集） | `cleaned` | `l1_baseline` | 61.4% | 25.5 | +55 → **+55** | All deterministic & acoustic sync gates passed |
| EP0164 | `[175]` | 月亮、星星、太阳的秘密（下集） | `cleaned` | `l1_baseline` | 59.2% | 18.6 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0165 | `[176]` | 少年侦探团消失事件 | `cleaned` | `alg2_dsp_dp` | 60.3% | 24.2 | +104 → **+18** | All deterministic & acoustic sync gates passed |
| EP0166 | `[177]` | 鸟取蜘蛛屋之怪（事件篇） | `cleaned` | `alg2_dsp_dp` | 51.2% | 26.9 | +146 → **+44** | All deterministic & acoustic sync gates passed |
| EP0167 | `[178]` | 鸟取蜘蛛屋之怪（疑惑篇） | `cleaned` | `alg2_dsp_dp` | 71.5% | 22.1 | +92 → **+3** | All deterministic & acoustic sync gates passed |
| EP0168 | `[179]` | 鸟取蜘蛛屋之怪（解决篇） | `cleaned` | `l1_baseline` | 55.3% | 17.2 | +11 → **+11** | All deterministic & acoustic sync gates passed |
| EP0169 | `[180]` | 维纳斯之吻 | `cleaned` | `l1_baseline` | 68.7% | 23.8 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0170 | `[181]` | 黑暗中的死角（上集） | `cleaned` | `alg2_dsp_dp` | 80.2% | 24.0 | +188 → **+19** | All deterministic & acoustic sync gates passed |
| EP0171 | `[182]` | 黑暗中的死角（下集） | `cleaned` | `alg2_dsp_dp` | 85.3% | 25.2 | +102 → **-1** | All deterministic & acoustic sync gates passed |
| EP0173 | `[184]` | 复活的死亡讯息（下集） | `cleaned` | `alg2_dsp_dp` | 83.9% | 28.0 | +194 → **+11** | All deterministic & acoustic sync gates passed |
| EP0174 | `[185, 186, 187, 188]` | 第二十年的杀机 | `cleaned` | `alg2_dsp_dp` | 75.9% | 32.1 | -9 → **+43** | All deterministic & acoustic sync gates passed |
| EP0175 | `[189]` | 惨遭四次杀害的男子 | `cleaned` | `l1_baseline` | 69.3% | 29.8 | +76 → **+76** | All deterministic & acoustic sync gates passed |
| EP0176 | `[190]` | 与黑暗组织的再会（灰原篇） | `cleaned` | `alg2_dsp_dp` | 54.4% | 29.3 | +159 → **+4** | All deterministic & acoustic sync gates passed |
| EP0179 | `[193]` | 咖啡店卡车直冲事件 | `cleaned` | `alg2_dsp_dp` | 82.6% | 33.8 | +98 → **+3** | All deterministic & acoustic sync gates passed |
| EP0180 | `[194]` | 红色杀机夜想曲（上集） | `cleaned` | `alg2_dsp_dp` | 84.0% | 29.9 | +178 → **-3** | All deterministic & acoustic sync gates passed |
| EP0181 | `[195]` | 红色杀机夜想曲（下集） | `cleaned` | `alg2_dsp_dp` | 92.2% | 29.2 | +114 → **-1** | All deterministic & acoustic sync gates passed |
| EP0182 | `[196]` | 九道门大搜索 | `cleaned` | `alg2_dsp_dp` | 90.6% | 27.9 | +139 → **+0** | All deterministic & acoustic sync gates passed |
| EP0183 | `[197]` | 危险的食谱 | `cleaned` | `l1_baseline` | 85.3% | 33.7 | -21 → **-21** | All deterministic & acoustic sync gates passed |
| EP0184 | `[198, 199]` | 诅咒假面在冷笑（1小时特别版） | `cleaned` | `alg2_dsp_dp` | 60.4% | 23.9 | -2 → **+1** | All deterministic & acoustic sync gates passed |
| EP0185 | `[200]` | 遇害的名侦探（上集） | `cleaned` | `alg2_dsp_dp` | 58.3% | 26.0 | +111 → **+17** | All deterministic & acoustic sync gates passed |
| EP0186 | `[201]` | 遇害的名侦探（下集） | `cleaned` | `l1_baseline` | 91.8% | 29.3 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0187 | `[202]` | 黑暗中的谜之枪声 | `cleaned` | `alg2_dsp_dp` | 91.8% | 31.4 | +107 → **+5** | All deterministic & acoustic sync gates passed |
| EP0189 | `[204]` | 生死一瞬间 | `cleaned` | `alg2_dsp_dp` | 71.3% | 26.2 | +141 → **-1** | All deterministic & acoustic sync gates passed |
| EP0190 | `[205]` | 生死一瞬间 | `cleaned` | `l1_baseline` | 87.5% | 33.3 | +16 → **+16** | All deterministic & acoustic sync gates passed |
| EP0191 | `[206]` | 生死一瞬间 | `cleaned` | `l1_baseline` | 72.5% | 33.9 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0192 | `[207]` | 生死一瞬间 | `cleaned` | `l1_baseline` | 80.5% | 28.0 | +71 → **+71** | All deterministic & acoustic sync gates passed |
| EP0193 | `[208]` | 生死一瞬间 | `cleaned` | `l1_baseline` | 81.6% | 27.9 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0194 | `[209]` | 意味深长的音乐盒（上集） | `cleaned` | `alg2_dsp_dp` | 86.8% | 28.4 | +64 → **-1** | All deterministic & acoustic sync gates passed |
| EP0195 | `[210]` | 意味深长的音乐盒（下集） | `cleaned` | `alg2_dsp_dp` | 63.8% | 28.4 | -83 → **+0** | All deterministic & acoustic sync gates passed |
| EP0196 | `[211]` | 看不见的凶器 小兰的首次推理 | `cleaned` | `l1_baseline` | 86.8% | 31.9 | +58 → **+58** | All deterministic & acoustic sync gates passed |
| EP0197 | `[212]` | 超级跑车的陷阱（上集） | `cleaned` | `l1_baseline` | 85.6% | 29.9 | +70 → **+70** | All deterministic & acoustic sync gates passed |
| EP0198 | `[213]` | 超级跑车的陷阱（下集） | `cleaned` | `l1_baseline` | 87.8% | 35.2 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0201 | `[216]` | 第十位乘客（上集） | `cleaned` | `l1_baseline` | 81.0% | 30.6 | +45 → **+45** | All deterministic & acoustic sync gates passed |
| EP0202 | `[217]` | 第十位乘客（下集） | `cleaned` | `l1_baseline` | 84.5% | 31.2 | +54 → **+54** | All deterministic & acoustic sync gates passed |
| EP0205 | `[220]` | 总局刑警恋爱物语3（上集） | `cleaned` | `l1_baseline` | 78.8% | 30.8 | +48 → **+48** | All deterministic & acoustic sync gates passed |
| EP0206 | `[221]` | 总局刑警恋爱物语3（下集） | `cleaned` | `l1_baseline` | 85.2% | 34.9 | +48 → **+48** | All deterministic & acoustic sync gates passed |
| EP0208 | `[223, 224]` | 通往迷宫的入口 | `cleaned` | `l1_baseline` | 83.2% | 35.0 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0209 | `[225]` | 龙神山坠崖事件 | `cleaned` | `alg2_dsp_dp` | 54.4% | 28.3 | +57 → **+9** | All deterministic & acoustic sync gates passed |
| EP0210 | `[226]` | 五彩传说的水中豪宅（上集） | `cleaned` | `alg2_dsp_dp` | 79.3% | 29.8 | +43 → **+1** | All deterministic & acoustic sync gates passed |
| EP0211 | `[227]` | 五彩传说的水中豪宅（下集） | `cleaned` | `l1_baseline` | 81.1% | 32.3 | +56 → **+56** | All deterministic & acoustic sync gates passed |
| EP0212 | `[228]` | 蘑菇、熊与侦探队（上集） | `cleaned` | `alg2_dsp_dp` | 73.0% | 28.5 | +49 → **+1** | All deterministic & acoustic sync gates passed |
| EP0213 | `[229]` | 蘑菇、熊与侦探队（下集） | `cleaned` | `alg2_dsp_dp` | 80.2% | 30.6 | +79 → **+15** | All deterministic & acoustic sync gates passed |
| EP0214 | `[230]` | 怀旧客房之谜事件 | `cleaned` | `l1_baseline` | 88.8% | 32.5 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0215 | `[231]` | 复仇海湾（上集） | `cleaned` | `alg2_dsp_dp` | 76.4% | 31.2 | +88 → **+8** | All deterministic & acoustic sync gates passed |
| EP0216 | `[232]` | 复仇海湾（下集） | `cleaned` | `alg2_dsp_dp` | 76.9% | 32.0 | +110 → **+41** | All deterministic & acoustic sync gates passed |
| EP0217 | `[233]` | 目暮尘封的秘密（上集） | `cleaned` | `l1_baseline` | 75.1% | 25.5 | +40 → **+40** | All deterministic & acoustic sync gates passed |
| EP0219 | `[235, 236, 237, 238]` | 名侦探齐聚一堂！工藤新一VS怪盗基德（2小时特别篇） | `cleaned` | `alg2_dsp_dp` | 94.6% | 0.4 | -4 → **-2** | All deterministic & acoustic sync gates passed |
| EP0220 | `[239]` | 满口谎言的委托人（上集） | `cleaned` | `l1_baseline` | 76.0% | 32.8 | +64 → **+64** | All deterministic & acoustic sync gates passed |
| EP0221 | `[240]` | 满口谎言的委托人（下集） | `cleaned` | `l1_baseline` | 84.1% | 28.5 | +46 → **+46** | All deterministic & acoustic sync gates passed |
| EP0222 | `[241]` | 人鱼失踪记（事件篇） | `cleaned` | `l1_baseline` | 67.2% | 31.6 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0223 | `[242]` | 人鱼失踪记（推理篇） | `cleaned` | `l1_baseline` | 64.1% | 24.7 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0225 | `[244]` | 生意兴隆的秘密 | `cleaned` | `l1_baseline` | 74.0% | 28.9 | +90 → **+90** | All deterministic & acoustic sync gates passed |
| EP0226 | `[245]` | 格斗游戏的陷阱（上集） | `cleaned` | `l1_baseline` | 67.6% | 18.4 | +51 → **+51** | All deterministic & acoustic sync gates passed |
| EP0231 | `[250]` | 神秘乘客（下集） | `cleaned` | `alg2_dsp_dp` | 70.6% | 36.6 | +6 → **+21** | All deterministic & acoustic sync gates passed |
| EP0234 | `[253]` | 未消失的证据（下集） | `cleaned` | `l1_baseline` | 73.0% | 34.6 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0238 | `[257]` | 大阪“3K”事件（上集） | `cleaned` | `alg2_dsp_dp` | 77.9% | 35.0 | +38 → **+1** | All deterministic & acoustic sync gates passed |
| EP0241 | `[260]` | 新干线护送事件（下集） | `cleaned` | `l1_baseline` | 77.8% | 30.8 | -16 → **-16** | All deterministic & acoustic sync gates passed |
| EP0242 | `[261]` | 少年元太的灾难 | `cleaned` | `alg2_dsp_dp` | 76.8% | 34.6 | +67 → **+37** | All deterministic & acoustic sync gates passed |
| EP0244 | `[263]` | 毛利小五郎的冒充者（下集） | `cleaned` | `alg2_dsp_dp` | 77.7% | 31.8 | +155 → **+14** | All deterministic & acoustic sync gates passed |
| EP0245 | `[264]` | 向日葵馆的枪声 | `cleaned` | `l1_baseline` | 73.2% | 34.6 | +51 → **+51** | All deterministic & acoustic sync gates passed |
| EP0247 | `[266]` | 网中谜（下集） | `cleaned` | `l1_baseline` | 77.8% | 37.5 | +42 → **+42** | All deterministic & acoustic sync gates passed |
| EP0248 | `[267]` | 疗养森林的不在场证明 | `cleaned` | `l1_baseline` | 81.5% | 39.8 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0252 | `[271]` | 画中的绑架犯 | `cleaned` | `l1_baseline` | 66.3% | 32.0 | +82 → **+82** | All deterministic & acoustic sync gates passed |
| EP0253 | `[272]` | 总局刑警恋爱物语4（上集） | `cleaned` | `l1_baseline` | 54.6% | 26.1 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0256 | `[275]` | 松江玉造连句大战14回合（下集） | `cleaned` | `l1_baseline` | 61.2% | 33.2 | +44 → **+44** | All deterministic & acoustic sync gates passed |
| EP0257 | `[276]` | 世界奇妙天谴 | `cleaned` | `l1_baseline` | 70.2% | 1.0 | +53 → **+53** | All deterministic & acoustic sync gates passed |
| EP0258 | `[277]` | 来自芝加哥的男子（上集） | `cleaned` | `l1_baseline` | 75.7% | 0.8 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0259 | `[278]` | 来自芝加哥的男子（下集） | `cleaned` | `alg2_dsp_dp` | 76.2% | 1.1 | +10 → **+3** | All deterministic & acoustic sync gates passed |
| EP0261 | `[280]` | 雪夜的恐怖传说（上集） | `cleaned` | `l1_baseline` | 77.1% | 1.0 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0262 | `[281]` | 雪夜的恐怖传说（下集） | `uploaded` | `l1_baseline` | 77.5% | 1.0 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0263 | `[282, 283, 284, 285]` | 大阪双重谜案浪花剑客与太阁之城（2小时特别版） | `cleaned` | `alg2_dsp_dp` | 88.5% | 0.2 | +66 → **-0** | All deterministic & acoustic sync gates passed |
| EP0264 | `[286]` | 法庭的对决 妃VS小五郎（上集） | `cleaned` | `l1_baseline` | 59.0% | 1.3 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0265 | `[287]` | 法庭的对决 妃VS小五郎（下集） | `cleaned` | `alg2_dsp_dp` | 59.8% | 1.4 | +129 → **+1** | All deterministic & acoustic sync gates passed |
| EP0266 | `[288]` | 情人节的真相（事件篇） | `cleaned` | `l1_baseline` | 83.2% | 0.8 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0267 | `[289]` | 情人节的真相（推理篇） | `cleaned` | `l1_baseline` | 74.8% | 1.2 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0268 | `[290]` | 情人节的真相（解决篇） | `cleaned` | `l1_baseline` | 68.4% | 1.0 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0269 | `[291]` | 犯罪的遗物（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0270 | `[292]` | 犯罪的遗物（下集） | `cleaned` | `l1_baseline` | 82.0% | 1.0 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0271 | `[293]` | 隐藏并匆忙省略（上集） | `cleaned` | `alg2_dsp_dp` | 74.9% | 1.1 | -13 → **-1** | All deterministic & acoustic sync gates passed |
| EP0272 | `[294]` | 隐藏并匆忙省略（下集） | `cleaned` | `l1_baseline` | 65.5% | 1.4 | +36 → **+36** | All deterministic & acoustic sync gates passed |
| EP0273 | `[295]` | 猜谜婆婆失踪事件 | `cleaned` | `l1_baseline` | 70.2% | 1.1 | -11 → **-11** | All deterministic & acoustic sync gates passed |
| EP0274 | `[296]` | 幽灵鬼屋的真相（上集） | `cleaned` | `l1_baseline` | 73.3% | 0.9 | +7 → **+7** | All deterministic & acoustic sync gates passed |
| EP0275 | `[297]` | 幽灵鬼屋的真相（下集） | `cleaned` | `l1_baseline` | 84.0% | 1.1 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0276 | `[298]` | 警察手册遗失事件 | `cleaned` | `l1_baseline` | 70.5% | 0.9 | +54 → **+54** | All deterministic & acoustic sync gates passed |
| EP0277 | `[299]` | 英语教师VS关西名侦探（上集） | `cleaned` | `l1_baseline` | 71.1% | 1.1 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0278 | `[300]` | 英语教师VS关西名侦探（下集） | `cleaned` | `l1_baseline` | 65.7% | 1.3 | +19 → **+19** | All deterministic & acoustic sync gates passed |
| EP0279 | `[301]` | 疯狂足球的迷案（上集） | `cleaned` | `l1_baseline` | 73.7% | 1.3 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0280 | `[302]` | 疯狂足球的迷案（下集） | `cleaned` | `l1_baseline` | 70.1% | 1.2 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0281 | `[303]` | 小小的目击者们 | `cleaned` | `l1_baseline` | 87.3% | 0.8 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0282 | `[304]` | 水流石庭的古怪（上集） | `cleaned` | `alg2_dsp_dp` | 96.6% | 0.3 | +89 → **-1** | All deterministic & acoustic sync gates passed |
| EP0283 | `[305]` | 水流石庭的古怪（下集） | `cleaned` | `l1_baseline` | 68.4% | 1.0 | +44 → **+44** | All deterministic & acoustic sync gates passed |
| EP0284 | `[306]` | 中华街 雨中的似曾相识（上集） | `cleaned` | `l1_baseline` | 96.1% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0285 | `[307]` | 中华街 雨中的似曾相识（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0286 | `[308]` | 工藤新一的纽约事件（事件篇） | `cleaned` | `l1_baseline` | 97.0% | 0.5 | -0 → **-0** | All deterministic & acoustic sync gates passed |
| EP0287 | `[309]` | 工藤新一的纽约事件（推理篇） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0288 | `[310]` | 工藤新一的纽约事件（解决篇） | `cleaned` | `alg2_dsp_dp` | 97.4% | 0.4 | +119 → **+20** | All deterministic & acoustic sync gates passed |
| EP0289 | `[311]` | 光彦森林迷失记（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0290 | `[312]` | 光彦森林迷失记（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.4 | -17 → **-17** | All deterministic & acoustic sync gates passed |
| EP0291 | `[313]` | 孤岛公主与龙宫城（事件篇） | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.4 | +250 → **-0** | All deterministic & acoustic sync gates passed |
| EP0292 | `[314]` | 孤岛公主与龙宫城（探索篇） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0293 | `[315]` | 孤岛公主与龙宫城（解决篇） | `cleaned` | `l1_baseline` | 97.4% | 0.1 | +53 → **+53** | All deterministic & acoustic sync gates passed |
| EP0294 | `[316]` | 爱与决断的扣球（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +34 → **+34** | All deterministic & acoustic sync gates passed |
| EP0295 | `[317]` | 爱与决断的扣球（下集） | `cleaned` | `l1_baseline` | 97.4% | 0.2 | +34 → **+34** | All deterministic & acoustic sync gates passed |
| EP0296 | `[318]` | 屋形船 夺命海钓 | `cleaned` | `l1_baseline` | 97.0% | 5.9 | +40 → **+40** | All deterministic & acoustic sync gates passed |
| EP0297 | `[319]` | 法庭的对决Ⅱ 妃VS九条（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.5 | +46 → **+46** | All deterministic & acoustic sync gates passed |
| EP0298 | `[320]` | 法庭的对决Ⅱ 妃VS九条（下集） | `cleaned` | `alg2_dsp_dp` | 97.1% | 0.2 | +89 → **-0** | All deterministic & acoustic sync gates passed |
| EP0299 | `[321]` | 关门海峡的友情与杀机（上集） | `cleaned` | `alg2_dsp_dp` | 98.0% | 0.2 | +56 → **+0** | All deterministic & acoustic sync gates passed |
| EP0300 | `[322]` | 关门海峡的友情与杀机（下集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.7 | +118 → **+0** | All deterministic & acoustic sync gates passed |
| EP0301 | `[323]` | 恶意与圣者的游行（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0302 | `[324]` | 恶意与圣者的游行（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.8 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0303 | `[325]` | 归来的被害者 | `cleaned` | `l1_baseline` | 100.0% | 0.3 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0304 | `[326, 327, 328, 329]` | 震撼的警政厅 1200万人质（2小时特别篇） | `cleaned` | `l1_baseline` | 90.3% | 19.9 | -24 → **-24** | All deterministic & acoustic sync gates passed |
| EP0305 | `[330]` | 看不见的嫌疑人（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -51 → **-51** | All deterministic & acoustic sync gates passed |
| EP0306 | `[331]` | 看不见的嫌疑人（下集） | `cleaned` | `l1_baseline` | 97.5% | 0.4 | -21 → **-21** | All deterministic & acoustic sync gates passed |
| EP0307 | `[332]` | 遗留的无声证言（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0308 | `[333]` | 遗留的无声证言（下集） | `cleaned` | `l1_baseline` | 98.5% | 0.8 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0309 | `[334]` | 与黑色组织的接触（交涉篇） | `cleaned` | `l1_baseline` | 97.8% | 0.4 | -19 → **-19** | All deterministic & acoustic sync gates passed |
| EP0310 | `[335]` | 与黑色组织的接触（追缉篇） | `cleaned` | `l1_baseline` | 97.9% | 0.6 | -19 → **-19** | All deterministic & acoustic sync gates passed |
| EP0311 | `[336]` | 与黑色组织的接触（决死篇） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -20 → **-20** | All deterministic & acoustic sync gates passed |
| EP0312 | `[337]` | 夕阳染红的女儿节娃娃（上集） | `cleaned` | `alg2_dsp_dp` | 97.4% | 0.1 | +81 → **-0** | All deterministic & acoustic sync gates passed |
| EP0313 | `[338]` | 夕阳染红的女儿节娃娃（下集） | `cleaned` | `l1_baseline` | 97.3% | 0.5 | -20 → **-20** | All deterministic & acoustic sync gates passed |
| EP0314 | `[339]` | 扶手毁损的瞭望台 | `cleaned` | `l1_baseline` | 97.7% | 0.2 | -28 → **-28** | All deterministic & acoustic sync gates passed |
| EP0315 | `[340]` | 阳光照耀的地方 | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -22 → **-22** | All deterministic & acoustic sync gates passed |
| EP0316 | `[341]` | 被玷污的假面英雄（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | -22 → **-22** | All deterministic & acoustic sync gates passed |
| EP0317 | `[342]` | 被玷污的假面英雄（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.2 | -28 → **-28** | All deterministic & acoustic sync gates passed |
| EP0318 | `[343]` | 幸运的雪茄盒（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | -23 → **-23** | All deterministic & acoustic sync gates passed |
| EP0319 | `[344]` | 幸运的雪茄盒（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | -24 → **-24** | All deterministic & acoustic sync gates passed |
| EP0320 | `[345]` | 忍法制造不在场证明之术 | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.2 | -22 → **-1** | All deterministic & acoustic sync gates passed |
| EP0321 | `[346]` | 消失的绑架逃逸车（上集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.8 | -27 → **-1** | All deterministic & acoustic sync gates passed |
| EP0322 | `[347]` | 消失的绑架逃逸车（下集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 2.5 | +162 → **-0** | All deterministic & acoustic sync gates passed |
| EP0323 | `[348]` | 服部平次走投无路！（上集） | `cleaned` | `l1_baseline` | 98.2% | 0.2 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0324 | `[349]` | 服部平次走投无路！（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -34 → **-34** | All deterministic & acoustic sync gates passed |
| EP0325 | `[350]` | 火焰中的赤兔马（事件篇） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | -37 → **-37** | All deterministic & acoustic sync gates passed |
| EP0326 | `[351]` | 火焰中的赤兔马（搜查篇） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.3 | +94 → **-0** | All deterministic & acoustic sync gates passed |
| EP0327 | `[352]` | 火焰中的赤兔马（解决篇） | `cleaned` | `alg2_dsp_dp` | 97.9% | 1.6 | -70 → **-1** | All deterministic & acoustic sync gates passed |
| EP0328 | `[353]` | 生日葡萄酒之谜 | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -10 → **-10** | All deterministic & acoustic sync gates passed |
| EP0329 | `[354]` | 用钱买不到的友情（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -28 → **-28** | All deterministic & acoustic sync gates passed |
| EP0330 | `[355]` | 用钱买不到的友情（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -11 → **-11** | All deterministic & acoustic sync gates passed |
| EP0331 | `[356]` | 疑惑的辣味咖喱（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -36 → **-36** | All deterministic & acoustic sync gates passed |
| EP0332 | `[357]` | 疑惑的辣味咖喱（下集） | `cleaned` | `alg2_dsp_dp` | 97.5% | 4.6 | +71 → **+0** | All deterministic & acoustic sync gates passed |
| EP0333 | `[358]` | 相似的两位公主（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | -11 → **-11** | All deterministic & acoustic sync gates passed |
| EP0334 | `[359]` | 相似的两位公主（下集） | `cleaned` | `alg2_dsp_dp` | 97.8% | 0.4 | -28 → **+1** | All deterministic & acoustic sync gates passed |
| EP0335 | `[360]` | 东都现像所的秘密（上集） | `cleaned` | `l1_baseline` | 97.5% | 0.3 | -29 → **-29** | All deterministic & acoustic sync gates passed |
| EP0336 | `[361]` | 东都现像所的秘密（下集） | `cleaned` | `alg2_dsp_dp` | 97.4% | 0.3 | +128 → **-1** | All deterministic & acoustic sync gates passed |
| EP0337 | `[362]` | 坠落事件的内幕 | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.2 | +60 → **+0** | All deterministic & acoustic sync gates passed |
| EP0338 | `[363]` | 四台保时捷（上集） | `cleaned` | `l1_baseline` | 97.4% | 0.4 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0339 | `[364]` | 四台保时捷（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0340 | `[365]` | 厕所中隐藏的秘密（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0341 | `[366]` | 厕所中隐藏的秘密（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.4 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0342 | `[367, 368]` | 豪斯登堡的新娘（1小时特别篇） | `cleaned` | `l1_baseline` | 97.9% | 1.0 | +72 → **+72** | All deterministic & acoustic sync gates passed |
| EP0343 | `[369]` | 便利商店的陷阱（上集） | `cleaned` | `l1_baseline` | 96.4% | 0.1 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0344 | `[370]` | 便利商店的陷阱（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0345 | `[371, 372, 373, 374, 375]` | 与黑暗组织直面对决满月之夜的双重谜案（2.5小时特别篇） | `cleaned` | `l1_baseline` | 89.9% | 0.5 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0346 | `[376]` | 找寻臀部上的记号（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0347 | `[377]` | 找寻臀部上的记号（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0348 | `[378]` | 爱、幽灵、地球遗产（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0349 | `[379]` | 爱、幽灵、地球遗产（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0350 | `[380]` | 被遗忘的移动电话（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0351 | `[381]` | 被遗忘的移动电话（下集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.2 | +80 → **-2** | All deterministic & acoustic sync gates passed |
| EP0352 | `[382]` | 钓鱼大赛的悲剧（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0353 | `[383]` | 钓鱼大赛的悲剧（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.4 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0354 | `[384]` | 小小的委托人（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +51 → **+51** | All deterministic & acoustic sync gates passed |
| EP0355 | `[385]` | 小小的委托人（下集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.4 | +190 → **+0** | All deterministic & acoustic sync gates passed |
| EP0356 | `[386, 387]` | 怪盗基德令人惊异的空中漫步（1小时特别篇） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0357 | `[388]` | 恋人是春天的幻影 | `cleaned` | `l1_baseline` | 96.2% | 0.0 | +49 → **+49** | All deterministic & acoustic sync gates passed |
| EP0358 | `[389]` | 总局刑警恋爱物语5（上集） | `cleaned` | `l1_baseline` | 97.5% | 4.7 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0359 | `[390]` | 总局刑警恋爱物语5（下集） | `cleaned` | `l1_baseline` | 97.5% | 0.4 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0360 | `[391]` | 不可思议的春天甲虫 | `cleaned` | `l1_baseline` | 97.9% | 0.1 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0361 | `[392]` | 帝丹高中校园怪谈（上集） | `cleaned` | `l1_baseline` | 97.5% | 0.4 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0362 | `[393]` | 帝丹高中校园怪谈（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.3 | -9 → **-9** | All deterministic & acoustic sync gates passed |
| EP0363 | `[394]` | 都市里的乌鸦 | `cleaned` | `l1_baseline` | 97.9% | 0.7 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0364 | `[395]` | 共时性杀人事件（上集） | `cleaned` | `l1_baseline` | 97.4% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0365 | `[396]` | 共时性杀人事件（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0366 | `[397]` | 众目睽睽下的码头惨剧（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0367 | `[398]` | 众目睽睽下的码头惨剧（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0368 | `[399]` | 魔女栖息的糕点屋 | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0369 | `[400]` | 幸运儿疑案 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0370 | `[401]` | 逃亡的游戏软件 | `cleaned` | `l1_baseline` | 97.9% | 5.5 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0371 | `[402]` | 无言的航线（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0372 | `[403]` | 无言的航线（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0373 | `[404]` | 剧毒蜘蛛的陷阱 | `cleaned` | `l1_baseline` | 97.7% | 0.1 | -10 → **-10** | All deterministic & acoustic sync gates passed |
| EP0374 | `[405]` | 星星与香烟的暗号（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +53 → **+53** | All deterministic & acoustic sync gates passed |
| EP0375 | `[406]` | 星星与香烟的暗号（下集） | `cleaned` | `l1_baseline` | 97.5% | 17.3 | +37 → **+37** | All deterministic & acoustic sync gates passed |
| EP0376 | `[407]` | 期限是15时！ | `cleaned` | `l1_baseline` | 97.8% | 0.2 | -10 → **-10** | All deterministic & acoustic sync gates passed |
| EP0377 | `[408]` | 桃太郎解谜之旅（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0378 | `[409]` | 桃太郎解谜之旅（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0379 | `[410]` | 温泉雪夜长袖和服事件（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0380 | `[411]` | 温泉雪夜长袖和服事件（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0381 | `[412]` | 谁的推理秀（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0382 | `[413]` | 谁的推理秀（下集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0383 | `[414, 415, 416, 417]` | 甲子园的奇迹！决不能输给无形的恶魔（2小时特别篇） | `cleaned` | `l1_baseline` | 89.5% | 0.5 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0384 | `[418]` | 目标是毛利小五郎 | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0385 | `[419]` | 斯特拉迪瓦里小提琴的不和协音（前奏曲） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0386 | `[420]` | 斯特拉迪瓦里小提琴的不和协音（间奏曲） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -33 → **-33** | All deterministic & acoustic sync gates passed |
| EP0387 | `[421]` | 斯特拉迪瓦里小提琴的不和协音（终曲） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0388 | `[422]` | 醉倒在萨摩的小五郎（上集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.2 | -9 → **-0** | All deterministic & acoustic sync gates passed |
| EP0389 | `[423]` | 醉倒在萨摩的小五郎（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0390 | `[424]` | 总局刑警恋爱物语6（上集） | `cleaned` | `l1_baseline` | 96.5% | 0.0 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0391 | `[425]` | 总局刑警恋爱物语6（下集） | `cleaned` | `l1_baseline` | 96.6% | 0.5 | -14 → **-14** | All deterministic & acoustic sync gates passed |
| EP0392 | `[426]` | 神秘的20cm身高差 | `cleaned` | `l1_baseline` | 96.1% | 0.3 | -33 → **-33** | All deterministic & acoustic sync gates passed |
| EP0393 | `[427]` | 疑似绑架案件 | `cleaned` | `l1_baseline` | 96.0% | 0.3 | +11 → **+11** | All deterministic & acoustic sync gates passed |
| EP0394 | `[428]` | 诡异宅院大冒险（封印篇） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -5 → **-5** | All deterministic & acoustic sync gates passed |
| EP0395 | `[429]` | 诡异宅院大冒险（机关篇） | `cleaned` | `l1_baseline` | 96.6% | 0.2 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0396 | `[430]` | 诡异宅院大冒险（解决篇） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -3 → **-3** | All deterministic & acoustic sync gates passed |
| EP0397 | `[431]` | 辛辣苦涩的甜美果汁 | `cleaned` | `l1_baseline` | 97.0% | 0.5 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0398 | `[432]` | 奇妙一家的委托（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0399 | `[433]` | 奇妙一家的委托（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.5 | -36 → **-36** | All deterministic & acoustic sync gates passed |
| EP0400 | `[434]` | 心存疑惑的小兰 | `cleaned` | `l1_baseline` | 96.9% | 0.1 | -18 → **-18** | All deterministic & acoustic sync gates passed |
| EP0401 | `[435]` | 珠宝强盗现行犯（上集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.1 | -53 → **-2** | All deterministic & acoustic sync gates passed |
| EP0402 | `[436]` | 珠宝强盗现行犯（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.1 | -27 → **-27** | All deterministic & acoustic sync gates passed |
| EP0403 | `[437]` | 不可思议的天使之馆（上集） | `cleaned` | `l1_baseline` | 97.3% | 0.1 | -16 → **-16** | All deterministic & acoustic sync gates passed |
| EP0404 | `[438]` | 不可思议的天使之馆（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0405 | `[439]` | 去叫救护车的男子 | `cleaned` | `l1_baseline` | 96.9% | 0.1 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0406 | `[440]` | 柯南平次的推理魔术（机关篇） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0407 | `[441]` | 柯南平次的推理魔术（宅第篇） | `cleaned` | `l1_baseline` | 97.9% | 0.0 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0408 | `[442]` | 柯南平次的推理魔术（解决篇） | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.2 | +62 → **+16** | All deterministic & acoustic sync gates passed |
| EP0409 | `[443]` | 舞台剧和绑架案同步进行（上集） | `cleaned` | `l1_baseline` | 97.4% | 0.2 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0410 | `[444]` | 舞台剧和绑架案同步进行（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0411 | `[445]` | 神社鸟居惊人暗号（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0412 | `[446]` | 神社鸟居惊人暗号（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0413 | `[447]` | 二分之一的完美犯罪之谜 | `cleaned` | `l1_baseline` | 96.6% | 0.1 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0414 | `[448]` | 追踪青鸟的侦探团 | `cleaned` | `l1_baseline` | 96.5% | 0.2 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0415 | `[449]` | 佛灭日出现的恶灵（事件篇） | `cleaned` | `l1_baseline` | 97.5% | 0.1 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0416 | `[450]` | 佛灭日出现的恶灵（疑惑篇） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0417 | `[451]` | 佛灭日出现的恶灵（解决篇） | `cleaned` | `l1_baseline` | 97.0% | 0.0 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0418 | `[452]` | 米花町阁楼之家 | `cleaned` | `l1_baseline` | 96.9% | 0.5 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0419 | `[453]` | 八岐大蛇之剑（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0420 | `[454]` | 八岐大蛇之剑（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0421 | `[455]` | 银杏色的初恋（上集） | `cleaned` | `l1_baseline` | 96.8% | 0.4 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0422 | `[456]` | 银杏色的初恋（下集） | `cleaned` | `alg2_dsp_dp` | 96.0% | 0.2 | -38 → **+1** | All deterministic & acoustic sync gates passed |
| EP0423 | `[457]` | 侦探团与毛毛虫四兄弟 | `cleaned` | `l1_baseline` | 96.1% | 0.4 | -5 → **-5** | All deterministic & acoustic sync gates passed |
| EP0424 | `[458]` | 小丑传来的相片邮件 | `cleaned` | `l1_baseline` | 97.0% | 0.1 | -5 → **-5** | All deterministic & acoustic sync gates passed |
| EP0425 | `[459, 460, 461, 462, 463]` | 黑色冲击！组织之手逼近的瞬间（2.5小时特别版） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.2 | -67 → **-1** | All deterministic & acoustic sync gates passed |
| EP0426 | `[464]` | 给小兰的情书 | `cleaned` | `l1_baseline` | 96.8% | 0.2 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0427 | `[465]` | 超秘密的上学路（上集） | `cleaned` | `l1_baseline` | 96.0% | 0.2 | +19 → **+19** | All deterministic & acoustic sync gates passed |
| EP0428 | `[466]` | 超秘密的上学路（下集） | `cleaned` | `l1_baseline` | 96.8% | 0.5 | +44 → **+44** | All deterministic & acoustic sync gates passed |
| EP0429 | `[467]` | 再也回不去的两人（上集） | `cleaned` | `alg2_dsp_dp` | 95.3% | 0.5 | +100 → **+2** | All deterministic & acoustic sync gates passed |
| EP0430 | `[468]` | 再也回不去的两人（下集） | `cleaned` | `l1_baseline` | 96.7% | 0.2 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0431 | `[469]` | 总局刑警恋爱物语7（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +55 → **+55** | All deterministic & acoustic sync gates passed |
| EP0432 | `[470]` | 总局刑警恋爱物语7（下集） | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.3 | +99 → **-1** | All deterministic & acoustic sync gates passed |
| EP0433 | `[471]` | 柯南怪小孩 | `cleaned` | `alg2_dsp_dp` | 93.1% | 0.2 | +123 → **+6** | All deterministic & acoustic sync gates passed |
| EP0434 | `[472]` | 名犬克尔立大功 | `cleaned` | `l1_baseline` | 96.5% | 0.2 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0435 | `[473]` | 侦探团特别专访（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.1 | +36 → **+36** | All deterministic & acoustic sync gates passed |
| EP0436 | `[474]` | 侦探团特别专访（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.0 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0438 | `[476]` | 钓鱼邮件追查记 | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0439 | `[477]` | 然后最好无人生还 | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.2 | +43 → **-12** | All deterministic & acoustic sync gates passed |
| EP0440 | `[478]` | 极限飞车特技 | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.4 | +11 → **+1** | All deterministic & acoustic sync gates passed |
| EP0441 | `[479]` | 通向死亡的“啊” | `cleaned` | `l1_baseline` | 96.5% | 0.1 | -20 → **-20** | All deterministic & acoustic sync gates passed |
| EP0442 | `[480]` | 被钢筋阻挡的男子 | `cleaned` | `l1_baseline` | 96.6% | 0.2 | -12 → **-12** | All deterministic & acoustic sync gates passed |
| EP0443 | `[481]` | 叹息拾潮（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0444 | `[482]` | 叹息拾潮（下集） | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.2 | -38 → **+5** | All deterministic & acoustic sync gates passed |
| EP0445 | `[483]` | 俄罗斯蓝猫的秘密 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -3 → **-3** | All deterministic & acoustic sync gates passed |
| EP0446 | `[484]` | 被封死的欧式窗（上集） | `cleaned` | `l1_baseline` | 97.1% | 0.2 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0447 | `[485]` | 被封死的欧式窗（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +36 → **+36** | All deterministic & acoustic sync gates passed |
| EP0448 | `[486]` | 目黑的秋刀鱼事件 | `cleaned` | `l1_baseline` | 99.6% | 0.2 | +35 → **+35** | All deterministic & acoustic sync gates passed |
| EP0449 | `[487, 488]` | 总局刑警恋爱物语 虚假的结婚典礼（1小时特别版） | `cleaned` | `l1_baseline` | 97.6% | 0.3 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0450 | `[489]` | 诡计VS魔术（上集） | `cleaned` | `alg2_dsp_dp` | 96.3% | 0.3 | +293 → **+0** | All deterministic & acoustic sync gates passed |
| EP0451 | `[490]` | 诡计VS魔术（下集） | `cleaned` | `l1_baseline` | 99.0% | 0.1 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0452 | `[491, 492]` | 金毗罗剧场魅影（1小时特别版） | `cleaned` | `l1_baseline` | 97.7% | 0.4 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0453 | `[493]` | 因缘与友情的试映会 | `cleaned` | `l1_baseline` | 96.9% | 0.1 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0454 | `[494]` | 颠倒的结局（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -0 → **-0** | All deterministic & acoustic sync gates passed |
| EP0455 | `[495]` | 颠倒的结局（下集） | `cleaned` | `l1_baseline` | 96.8% | 0.5 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0456 | `[496]` | 我心所爱的推理 | `cleaned` | `l1_baseline` | 97.0% | 0.5 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0457 | `[497]` | 园子的红色手帕（上集） | `cleaned` | `l1_baseline` | 97.7% | 0.1 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0458 | `[498]` | 园子的红色手帕（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0459 | `[499]` | 怪人 循规蹈矩的男子 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +16 → **+16** | All deterministic & acoustic sync gates passed |
| EP0460 | `[500]` | 1年B班大作战！ | `cleaned` | `l1_baseline` | 95.7% | 0.4 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0461 | `[501]` | 消失的一页 | `cleaned` | `l1_baseline` | 94.2% | 0.3 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0462 | `[502]` | 黑暗组织之影 小小目击者 | `cleaned` | `l1_baseline` | 88.3% | 0.5 | +18 → **+18** | All deterministic & acoustic sync gates passed |
| EP0463 | `[503]` | 黑暗组织之影 奇妙的照明 | `cleaned` | `l1_baseline` | 93.8% | 0.4 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0464 | `[504]` | 黑暗组织之影 神秘的高额报酬 | `cleaned` | `l1_baseline` | 96.6% | 0.5 | +37 → **+37** | All deterministic & acoustic sync gates passed |
| EP0465 | `[505]` | 黑暗组织之影 珍珠流星 | `cleaned` | `l1_baseline` | 93.8% | 0.4 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0466 | `[506]` | 打不破的雪人（上集） | `cleaned` | `l1_baseline` | 95.9% | 9.3 | +44 → **+44** | All deterministic & acoustic sync gates passed |
| EP0467 | `[507]` | 打不破的雪人（下集） | `cleaned` | `alg2_dsp_dp` | 94.9% | 0.1 | +52 → **-1** | All deterministic & acoustic sync gates passed |
| EP0468 | `[508]` | 池塘边的离奇事件 | `cleaned` | `l1_baseline` | 89.5% | 0.6 | +36 → **+36** | All deterministic & acoustic sync gates passed |
| EP0469 | `[509]` | 怪盗基德与四幅名画（上集） | `cleaned` | `l1_baseline` | 92.5% | 0.4 | +42 → **+42** | All deterministic & acoustic sync gates passed |
| EP0470 | `[510]` | 怪盗基德与四幅名画（下集） | `cleaned` | `l1_baseline` | 89.9% | 0.4 | - → **-** | All deterministic & acoustic sync gates passed |
| EP0471 | `[511]` | 失控的租赁汽车 | `cleaned` | `l1_baseline` | 92.2% | 0.3 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0472 | `[512]` | 工藤新一少年冒险（上集） | `cleaned` | `l1_baseline` | 89.8% | 0.2 | +19 → **+19** | All deterministic & acoustic sync gates passed |
| EP0473 | `[513]` | 工藤新一少年冒险（下集） | `cleaned` | `alg2_dsp_dp` | 95.5% | 0.3 | +20 → **-0** | All deterministic & acoustic sync gates passed |
| EP0474 | `[514]` | 妃英理律师之恋 | `cleaned` | `l1_baseline` | 94.1% | 0.3 | -41 → **-41** | All deterministic & acoustic sync gates passed |
| EP0475 | `[515]` | 恶运大奖 | `cleaned` | `l1_baseline` | 94.8% | 0.3 | -43 → **-43** | All deterministic & acoustic sync gates passed |
| EP0476 | `[516]` | 元太的必杀球（上集） | `cleaned` | `l1_baseline` | 96.4% | 0.5 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0477 | `[517]` | 元太的必杀球（下集） | `cleaned` | `l1_baseline` | 94.4% | 0.1 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0478 | `[518]` | 真实的30分钟 | `cleaned` | `l1_baseline` | 93.8% | 0.0 | -21 → **-21** | All deterministic & acoustic sync gates passed |
| EP0479 | `[519, 520, 521, 522]` | 与服部平次共度的3天（2小时特别版） | `cleaned` | `l1_baseline` | 93.8% | 0.2 | +10 → **+10** | All deterministic & acoustic sync gates passed |
| EP0480 | `[523]` | 黄色的不在场证明 | `cleaned` | `l1_baseline` | 92.1% | 0.3 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0481 | `[524]` | 山妖婆婆的利刃（上集） | `cleaned` | `l1_baseline` | 95.3% | 0.2 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0482 | `[525]` | 山妖婆婆的利刃（下集） | `cleaned` | `l1_baseline` | 93.5% | 0.3 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0483 | `[526]` | 消失的警察先生 | `cleaned` | `l1_baseline` | 99.9% | 0.2 | -25 → **-25** | All deterministic & acoustic sync gates passed |
| EP0484 | `[527]` | 黑色相片的下落（上集） | `cleaned` | `l1_baseline` | 99.8% | 0.5 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0485 | `[528]` | 黑色相片的下落（下集） | `cleaned` | `alg2_dsp_dp` | 99.9% | 0.1 | +64 → **+1** | All deterministic & acoustic sync gates passed |
| EP0486 | `[529]` | 从右向左的招财猫 | `cleaned` | `l1_baseline` | 99.4% | 0.2 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0487 | `[530, 531]` | 总局刑警恋爱物语8左手的无名指（1小时特别版） | `cleaned` | `alg2_dsp_dp` | 92.5% | 0.2 | +72 → **-1** | All deterministic & acoustic sync gates passed |
| EP0488 | `[532, 533]` | 电视台的恶魔（1小时特别版） | `cleaned` | `alg2_dsp_dp` | 93.0% | 0.7 | +75 → **+1** | All deterministic & acoustic sync gates passed |
| EP0490 | `[536, 537]` | 服部平次VS工藤新一滑雪场的推理对决（1小时特别版） | `cleaned` | `l1_baseline` | 93.0% | 0.2 | +43 → **+43** | All deterministic & acoustic sync gates passed |
| EP0491 | `[538]` | 红与黑的碰撞（开端） | `cleaned` | `l1_baseline` | 99.8% | 0.1 | +53 → **+53** | All deterministic & acoustic sync gates passed |
| EP0492 | `[539]` | 红与黑的碰撞（血缘） | `cleaned` | `l1_baseline` | 99.9% | 0.2 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0493 | `[540]` | 红与黑的碰撞（惨叫） | `cleaned` | `l1_baseline` | 99.9% | 0.5 | +11 → **+11** | All deterministic & acoustic sync gates passed |
| EP0494 | `[541]` | 红与黑的碰撞（冥土） | `cleaned` | `alg2_dsp_dp` | 99.9% | 0.4 | +62 → **-0** | All deterministic & acoustic sync gates passed |
| EP0495 | `[542]` | 红与黑的碰撞（昏睡） | `cleaned` | `l1_baseline` | 99.9% | 0.0 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0496 | `[543]` | 红与黑的碰撞（侵入） | `cleaned` | `l1_baseline` | 99.1% | 0.5 | -20 → **-20** | All deterministic & acoustic sync gates passed |
| EP0497 | `[544]` | 红与黑的碰撞（觉醒） | `cleaned` | `l1_baseline` | 99.9% | 0.1 | -13 → **-13** | All deterministic & acoustic sync gates passed |
| EP0498 | `[545]` | 红与黑的碰撞（搅乱） | `cleaned` | `l1_baseline` | 99.9% | 0.4 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0499 | `[546]` | 红与黑的碰撞（伪装） | `cleaned` | `l1_baseline` | 99.9% | 0.2 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0500 | `[547]` | 红与黑的碰撞（遗言） | `cleaned` | `l1_baseline` | 98.5% | 0.2 | -0 → **-0** | All deterministic & acoustic sync gates passed |
| EP0501 | `[548]` | 红与黑的碰撞（嫌疑） | `cleaned` | `l1_baseline` | 99.9% | 0.2 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0502 | `[549]` | 红与黑的碰撞（清白） | `cleaned` | `alg2_dsp_dp` | 99.6% | 0.2 | +91 → **+3** | All deterministic & acoustic sync gates passed |
| EP0503 | `[550]` | 红与黑的碰撞（决死） | `cleaned` | `l1_baseline` | 98.2% | 0.3 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0504 | `[551]` | 红与黑的碰撞（殉职） | `cleaned` | `l1_baseline` | 99.8% | 0.2 | -32 → **-32** | All deterministic & acoustic sync gates passed |
| EP0505 | `[552]` | 律师妃英理的证词（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0506 | `[553]` | 律师妃英理的证词（下集） | `cleaned` | `l1_baseline` | 95.9% | 0.1 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0507 | `[554]` | 卡拉OK包厢的死角（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0508 | `[555]` | 卡拉OK包厢的死角（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0509 | `[556]` | 红白黄色和侦探团 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0510 | `[557]` | 柯南VS双重暗号之谜 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0511 | `[558]` | 推理对决！新一VS冲矢昴 | `cleaned` | `l1_baseline` | 97.0% | 0.5 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0512 | `[559]` | 破碎的占星天宫图 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0513 | `[560]` | 产生杀意的咖啡香（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0514 | `[561]` | 产生杀意的咖啡香（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0515 | `[562, 563]` | 怪盗基德的瞬间移动魔术（1小时特别版） | `cleaned` | `l1_baseline` | 99.0% | 0.2 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0516 | `[564, 565]` | 风林火山 迷宫的铠甲武士（1小时特别版） | `cleaned` | `l1_baseline` | 99.0% | 0.3 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0517 | `[566]` | 风林火山 阴影与雷光的对决 | `cleaned` | `l1_baseline` | 97.1% | 0.2 | -10 → **-10** | All deterministic & acoustic sync gates passed |
| EP0518 | `[567]` | 明治维新神秘之旅（探索篇） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0519 | `[568]` | 明治维新神秘之旅（解读篇） | `cleaned` | `l1_baseline` | 97.5% | 0.2 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0520 | `[569]` | 红酒的告发 | `cleaned` | `l1_baseline` | 99.8% | 0.3 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0521 | `[570, 571]` | 杀人犯，工藤新一（1小时特别版） | `cleaned` | `l1_baseline` | 99.0% | 0.3 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0522 | `[572, 573]` | 新一的真实身份和小兰的眼泪（1小时特别版） | `cleaned` | `l1_baseline` | 99.2% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0523 | `[574]` | 真正想知道的事 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +59 → **+59** | All deterministic & acoustic sync gates passed |
| EP0524 | `[575]` | 憎恨的蓝色火花（上集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.4 | +75 → **+1** | All deterministic & acoustic sync gates passed |
| EP0525 | `[576]` | 憎恨的蓝色火花（下集） | `cleaned` | `l1_baseline` | 96.2% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0526 | `[577]` | 真凶送来的包裹 | `cleaned` | `l1_baseline` | 97.2% | 0.3 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0527 | `[578]` | 面具下隐藏的恶意 | `cleaned` | `l1_baseline` | 97.3% | 0.4 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0528 | `[579]` | 以柔克谜（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0529 | `[580]` | 以柔克谜（下集） | `cleaned` | `l1_baseline` | 98.9% | 0.3 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0530 | `[581]` | 都市传说的真相（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0531 | `[582]` | 都市传说的真相（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.2 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0532 | `[583]` | 初恋的伤痕 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +55 → **+55** | All deterministic & acoustic sync gates passed |
| EP0533 | `[584]` | 唤起过去的伤痕 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0534 | `[585]` | 新伤痕和吹口哨的男子 | `cleaned` | `l1_baseline` | 96.9% | 0.5 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0535 | `[586]` | 旧伤痕和刑警之魂 | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0536 | `[587]` | 消失名画的秘密 | `cleaned` | `l1_baseline` | 98.6% | 0.3 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0537 | `[588]` | 怪盗基德VS最强金库（上集） | `cleaned` | `l1_baseline` | 96.5% | 0.1 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0538 | `[589]` | 怪盗基德VS最强金库（下集） | `cleaned` | `l1_baseline` | 100.0% | 0.3 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0539 | `[590]` | 给愚者的遗产 | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +51 → **+51** | All deterministic & acoustic sync gates passed |
| EP0540 | `[591]` | 毛利小五郎侦探歇业之日（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +42 → **+42** | All deterministic & acoustic sync gates passed |
| EP0541 | `[592]` | 毛利小五郎侦探歇业之日（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +17 → **+17** | All deterministic & acoustic sync gates passed |
| EP0542 | `[593]` | 鱼儿消失的一角岩（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.1 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0543 | `[594]` | 鱼儿消失的一角岩（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0544 | `[595]` | 弹奏不和谐之音的手 | `cleaned` | `l1_baseline` | 98.9% | 0.3 | -20 → **-20** | All deterministic & acoustic sync gates passed |
| EP0545 | `[596]` | 雾中惨叫的魔女（上集） | `cleaned` | `l1_baseline` | 99.9% | 0.2 | -28 → **-28** | All deterministic & acoustic sync gates passed |
| EP0546 | `[597]` | 雾中惨叫的魔女（下集） | `cleaned` | `l1_baseline` | 96.8% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0547 | `[598]` | 和绑架犯在一起的两天（第一天） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0548 | `[599]` | 和绑架犯在一起的两天（第二天） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | -11 → **-11** | All deterministic & acoustic sync gates passed |
| EP0549 | `[600]` | 回转寿司之谜（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.1 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0550 | `[601]` | 回转寿司之谜（下集） | `cleaned` | `l1_baseline` | 100.0% | 0.3 | +33 → **+33** | All deterministic & acoustic sync gates passed |
| EP0551 | `[602]` | 凶手是元太的父亲（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +38 → **+38** | All deterministic & acoustic sync gates passed |
| EP0552 | `[603]` | 凶手是元太的父亲（下集） | `cleaned` | `l1_baseline` | 96.0% | 0.2 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0553 | `[604]` | THE侦讯室 | `cleaned` | `l1_baseline` | 96.2% | 0.2 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0554 | `[605]` | 鹳的探索之旅（小兰搜索篇） | `cleaned` | `l1_baseline` | 99.9% | 0.2 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0555 | `[606]` | 鹳的探索之旅（追踪阳菜篇） | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.1 | +100 → **+0** | All deterministic & acoustic sync gates passed |
| EP0556 | `[607]` | 恐怖的十字路口 | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.3 | +138 → **-1** | All deterministic & acoustic sync gates passed |
| EP0557 | `[608]` | 危险的二人组 | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.3 | +151 → **+0** | All deterministic & acoustic sync gates passed |
| EP0558 | `[609]` | 死亡之馆 赤壁（三顾之礼） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0559 | `[610]` | 死亡之馆 赤壁（掌中之物） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0560 | `[611]` | 死亡之馆 赤壁（逝者孔明） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0561 | `[612]` | 死亡之馆 赤壁（空城计） | `cleaned` | `l1_baseline` | 98.3% | 0.2 | +37 → **+37** | All deterministic & acoustic sync gates passed |
| EP0562 | `[613]` | 彩虹色的绑架 | `cleaned` | `l1_baseline` | 97.0% | 0.0 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0563 | `[614]` | 侦探团VS抢匪团（骚动） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +36 → **+36** | All deterministic & acoustic sync gates passed |
| EP0564 | `[615]` | 侦探团VS抢匪团（沉默） | `cleaned` | `l1_baseline` | 96.1% | 0.3 | +59 → **+59** | All deterministic & acoustic sync gates passed |
| EP0565 | `[616]` | 看不见的目击者 | `cleaned` | `l1_baseline` | 99.5% | 0.3 | +51 → **+51** | All deterministic & acoustic sync gates passed |
| EP0566 | `[617]` | 搭档是圣诞老人 | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.2 | +72 → **+1** | All deterministic & acoustic sync gates passed |
| EP0567 | `[618]` | 露天温泉从天而降的杀意 | `cleaned` | `l1_baseline` | 97.1% | 0.3 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0568 | `[619]` | 白鸟警官 樱花的回忆（上集） | `cleaned` | `l1_baseline` | 94.7% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0569 | `[620]` | 白鸟警官 樱花的回忆（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0570 | `[621]` | 证实几率为零的犯罪 | `cleaned` | `l1_baseline` | 99.5% | 0.3 | +25 → **+25** | All deterministic & acoustic sync gates passed |
| EP0571 | `[622]` | 妖怪仓库的寻宝战争（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0572 | `[623]` | 妖怪仓库的寻宝战争（下集） | `cleaned` | `alg2_dsp_dp` | 96.8% | 0.3 | -69 → **+0** | All deterministic & acoustic sync gates passed |
| EP0573 | `[624]` | 令人害羞的护身符的下落（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.3 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0574 | `[625]` | 令人害羞的护身符的下落（下集） | `cleaned` | `l1_baseline` | 96.4% | 0.4 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0575 | `[626]` | 黑色洋装的不在场证明（上集） | `cleaned` | `alg2_dsp_dp` | 97.7% | 0.1 | +115 → **+8** | All deterministic & acoustic sync gates passed |
| EP0576 | `[627]` | 黑色洋装的不在场证明（下集） | `cleaned` | `l1_baseline` | 98.3% | 0.1 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0577 | `[628]` | 萤火虫照亮的真相 | `cleaned` | `l1_baseline` | 97.0% | 0.0 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0578 | `[629]` | 引发危机的红色前兆 | `cleaned` | `l1_baseline` | 99.9% | 0.4 | +43 → **+43** | All deterministic & acoustic sync gates passed |
| EP0579 | `[630]` | 黑色13的暗示 | `cleaned` | `l1_baseline` | 97.7% | 0.3 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0580 | `[631]` | 步步逼近的黑色期限 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +45 → **+45** | All deterministic & acoustic sync gates passed |
| EP0581 | `[632]` | 摇曳的红色目标 | `cleaned` | `l1_baseline` | 100.0% | 0.2 | +58 → **+58** | All deterministic & acoustic sync gates passed |
| EP0582 | `[633]` | 僵尸死亡之夜 | `cleaned` | `l1_baseline` | 98.4% | 0.1 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0583 | `[634]` | 小林老师的恋情 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0584 | `[635]` | 白鸟警官的失恋 | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0585 | `[636]` | 超越时空的樱花之恋 | `cleaned` | `l1_baseline` | 97.7% | 0.1 | +25 → **+25** | All deterministic & acoustic sync gates passed |
| EP0586 | `[637]` | 消失于黑暗中的麒麟角 | `cleaned` | `l1_baseline` | 97.7% | 0.2 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0587 | `[638]` | 基德VS四神侦探团 | `cleaned` | `l1_baseline` | 99.9% | 0.5 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0588 | `[639]` | 屋顶农园的陷阱 | `cleaned` | `l1_baseline` | 97.0% | 0.1 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0589 | `[640]` | 最糟糕的生日（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0590 | `[641]` | 最糟糕的生日（下集） | `cleaned` | `l1_baseline` | 98.0% | 0.2 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0591 | `[642]` | 拥有水族馆的家 | `cleaned` | `l1_baseline` | 96.0% | 0.3 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0592 | `[643]` | 猴子与熊手的追捕令（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +53 → **+53** | All deterministic & acoustic sync gates passed |
| EP0593 | `[644]` | 猴子与熊手的追捕令（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.0 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0594 | `[645]` | 广岛宫岛的七大不可思议之旅（宫岛篇） | `cleaned` | `l1_baseline` | 97.0% | 0.0 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0595 | `[646]` | 广岛宫岛的七大不可思议之旅（广岛篇） | `cleaned` | `l1_baseline` | 96.9% | 0.5 | +18 → **+18** | All deterministic & acoustic sync gates passed |
| EP0596 | `[647]` | 坠楼的不在场证明 | `cleaned` | `l1_baseline` | 97.0% | 0.1 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0597 | `[648]` | 蒸气密室的剧本（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0598 | `[649]` | 蒸气密室的剧本（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0599 | `[650]` | 正义的使者 | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0600 | `[651]` | 河童之梦（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +38 → **+38** | All deterministic & acoustic sync gates passed |
| EP0601 | `[652]` | 河童之梦（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +50 → **+50** | All deterministic & acoustic sync gates passed |
| EP0603 | `[654]` | 降灵会W密室事件（第一个密室） | `cleaned` | `l1_baseline` | 97.5% | 0.3 | +24 → **+24** | All deterministic & acoustic sync gates passed |
| EP0604 | `[655]` | 降灵会W密室事件（第二个密室） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0605 | `[656]` | 降灵会W密室事件（密室开放） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0606 | `[657]` | 法庭的对决Ⅳ | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +48 → **+48** | All deterministic & acoustic sync gates passed |
| EP0607 | `[658]` | 法庭的对决Ⅳ | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0608 | `[659]` | 背叛的白色情人节（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0609 | `[660]` | 背叛的白色情人节（下集） | `cleaned` | `l1_baseline` | 95.9% | 0.3 | -40 → **-40** | All deterministic & acoustic sync gates passed |
| EP0610 | `[661]` | 被害者是Kudou Shinichi | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -21 → **-21** | All deterministic & acoustic sync gates passed |
| EP0611 | `[662]` | 犬伏城 炎之魔犬（鬼火之章） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -49 → **-49** | All deterministic & acoustic sync gates passed |
| EP0612 | `[663]` | 犬伏城 炎之魔犬（足迹之章） | `cleaned` | `alg2_dsp_dp` | 97.8% | 0.3 | -79 → **+1** | All deterministic & acoustic sync gates passed |
| EP0613 | `[664]` | 犬伏城 炎之魔犬（公主之章） | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.1 | -98 → **+1** | All deterministic & acoustic sync gates passed |
| EP0614 | `[665]` | 日记奏出的秘密（上集） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.4 | -107 → **+13** | All deterministic & acoustic sync gates passed |
| EP0615 | `[666]` | 日记奏出的秘密（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +40 → **+40** | All deterministic & acoustic sync gates passed |
| EP0616 | `[667]` | 福尔摩斯默示录（名侦探的弟子） | `cleaned` | `l1_baseline` | 97.9% | 0.5 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0617 | `[668]` | 福尔摩斯默示录（Love is 0） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0618 | `[669]` | 福尔摩斯默示录（撒旦） | `cleaned` | `l1_baseline` | 97.9% | 32.9 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0619 | `[670]` | 福尔摩斯默示录（Code break） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +39 → **+39** | All deterministic & acoustic sync gates passed |
| EP0620 | `[671]` | 福尔摩斯默示录（草地女王） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0621 | `[672]` | 福尔摩斯默示录（0 is Start） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0622 | `[673]` | 紧急事件252（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.0 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0623 | `[674]` | 紧急事件252（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0624 | `[675]` | 初恋的录影信 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +47 → **+47** | All deterministic & acoustic sync gates passed |
| EP0625 | `[676]` | 手术室惊魂（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.1 | +61 → **+61** | All deterministic & acoustic sync gates passed |
| EP0626 | `[677]` | 手术室惊魂（下集） | `cleaned` | `alg2_dsp_dp` | 99.5% | 0.2 | +67 → **+2** | All deterministic & acoustic sync gates passed |
| EP0627 | `[678]` | 柯南与基德的龙马宝物攻防战（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | -16 → **-16** | All deterministic & acoustic sync gates passed |
| EP0628 | `[679]` | 柯南与基德的龙马宝物攻防战（下集） | `cleaned` | `l1_baseline` | 96.7% | 0.2 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0629 | `[680]` | 宣传片拍摄事件（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +54 → **+54** | All deterministic & acoustic sync gates passed |
| EP0630 | `[681]` | 宣传片拍摄事件（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.0 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0631 | `[682]` | 花钟见证的真相 | `cleaned` | `l1_baseline` | 99.4% | 0.2 | +45 → **+45** | All deterministic & acoustic sync gates passed |
| EP0632 | `[683]` | 时间守护者之剑（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +72 → **+72** | All deterministic & acoustic sync gates passed |
| EP0633 | `[684]` | 时间守护者之剑（下集） | `cleaned` | `l1_baseline` | 95.9% | 0.4 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0634 | `[685]` | 犯罪现场是超级小店 | `cleaned` | `l1_baseline` | 98.7% | 0.5 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0635 | `[686]` | 小心减肥的陷阱 | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +30 → **+30** | All deterministic & acoustic sync gates passed |
| EP0636 | `[687]` | 世界上最想听的一堂课（上集） | `cleaned` | `l1_baseline` | 94.3% | 0.0 | +52 → **+52** | All deterministic & acoustic sync gates passed |
| EP0637 | `[688]` | 世界上最想听的一堂课（下集） | `cleaned` | `alg2_dsp_dp` | 93.9% | 0.2 | +7 → **+1** | All deterministic & acoustic sync gates passed |
| EP0638 | `[689]` | 解开红叶公馆之谜（上集） | `cleaned` | `l1_baseline` | 96.5% | 0.5 | -9 → **-9** | All deterministic & acoustic sync gates passed |
| EP0639 | `[690]` | 解开红叶公馆之谜（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0640 | `[691]` | 八张素描画的记忆之旅（冈山篇） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0641 | `[692]` | 八张素描画的记忆之旅（仓敷篇） | `cleaned` | `l1_baseline` | 98.0% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0643 | `[694]` | 纸牌游戏千钧一发（下集） | `cleaned` | `l1_baseline` | 97.6% | 0.2 | +11 → **+11** | All deterministic & acoustic sync gates passed |
| EP0644 | `[695]` | 好吃到要命的拉面（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.1 | -8 → **-8** | All deterministic & acoustic sync gates passed |
| EP0645 | `[696]` | 好吃到要命的拉面（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +25 → **+25** | All deterministic & acoustic sync gates passed |
| EP0646 | `[697]` | 幽灵饭店的推理对决（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +28 → **+28** | All deterministic & acoustic sync gates passed |
| EP0647 | `[698]` | 幽灵饭店的推理对决（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0648 | `[699]` | 侦探事务所挟持事件（突发） | `cleaned` | `l1_baseline` | 97.0% | 0.1 | +73 → **+73** | All deterministic & acoustic sync gates passed |
| EP0649 | `[700]` | 侦探事务所挟持事件（狙击） | `cleaned` | `l1_baseline` | 100.0% | 0.4 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0650 | `[701]` | 侦探事务所挟持事件（解放） | `cleaned` | `alg2_dsp_dp` | 96.9% | 0.2 | +59 → **-1** | All deterministic & acoustic sync gates passed |
| EP0651 | `[702, 703]` | 柯南VS平次东西侦探推理对决（1小时特别版） | `cleaned` | `alg2_dsp_dp` | 97.6% | 0.2 | +92 → **+1** | All deterministic & acoustic sync gates passed |
| EP0652 | `[704]` | 毒和幻的设计（EYE） | `cleaned` | `alg2_dsp_dp` | 97.0% | 0.4 | +10 → **+1** | All deterministic & acoustic sync gates passed |
| EP0653 | `[705]` | 毒和幻的设计（S） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0654 | `[706]` | 毒和幻的设计（Poison） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0655 | `[707]` | 毒和幻的设计（Illusion） | `cleaned` | `l1_baseline` | 96.7% | 0.4 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0656 | `[708]` | 博士的影音网站（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.3 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0657 | `[709]` | 博士的影音网站（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.1 | -5 → **-5** | All deterministic & acoustic sync gates passed |
| EP0658 | `[710]` | 巧克力的火热陷阱 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0659 | `[711]` | 初恋情人的共同调查（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | -2 → **-2** | All deterministic & acoustic sync gates passed |
| EP0660 | `[712]` | 初恋情人的共同调查（下集） | `cleaned` | `l1_baseline` | 96.8% | 0.2 | +29 → **+29** | All deterministic & acoustic sync gates passed |
| EP0661 | `[713]` | 小五郎先生是一个好人（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0662 | `[714]` | 小五郎先生是一个好人（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +42 → **+42** | All deterministic & acoustic sync gates passed |
| EP0663 | `[715]` | 追捕深山锹形虫 | `cleaned` | `l1_baseline` | 97.2% | 0.1 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0664 | `[716]` | 名犬克尔立大功2 | `cleaned` | `l1_baseline` | 96.9% | 0.4 | -7 → **-7** | All deterministic & acoustic sync gates passed |
| EP0665 | `[717]` | 令人疑惑的姓名缩写字母“K” | `cleaned` | `l1_baseline` | 97.7% | 0.2 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0666 | `[718]` | 雨夜的恐吓犯 | `cleaned` | `l1_baseline` | 96.9% | 0.3 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0667 | `[719]` | 婚礼前夕（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.1 | -4 → **-4** | All deterministic & acoustic sync gates passed |
| EP0668 | `[720]` | 婚礼前夕（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.1 | +21 → **+21** | All deterministic & acoustic sync gates passed |
| EP0669 | `[721]` | 暗黑之塔的秘宝（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | -6 → **-6** | All deterministic & acoustic sync gates passed |
| EP0670 | `[722]` | 暗黑之塔的秘宝（下集） | `cleaned` | `l1_baseline` | 98.8% | 0.2 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0671 | `[723]` | 侦探们的夜想曲（案件） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +16 → **+16** | All deterministic & acoustic sync gates passed |
| EP0672 | `[724]` | 侦探们的夜想曲（诱拐） | `cleaned` | `l1_baseline` | 97.0% | 0.4 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0673 | `[725]` | 侦探们的夜想曲（推理） | `cleaned` | `l1_baseline` | 96.6% | 0.4 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0674 | `[726]` | 侦探们的夜想曲（波本） | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0675 | `[727]` | 一点都不能原谅（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +17 → **+17** | All deterministic & acoustic sync gates passed |
| EP0676 | `[728]` | 一点都不能原谅（下集） | `cleaned` | `l1_baseline` | 96.2% | 0.3 | +16 → **+16** | All deterministic & acoustic sync gates passed |
| EP0677 | `[729]` | 没有足迹的沙滩 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +16 → **+16** | All deterministic & acoustic sync gates passed |
| EP0678 | `[730]` | 长崎推理剧场（幕末篇） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | +17 → **+17** | All deterministic & acoustic sync gates passed |
| EP0679 | `[731]` | 长崎推理剧场（现代篇） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0680 | `[732]` | 仙人掌狂想曲 | `cleaned` | `l1_baseline` | 98.0% | 0.2 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0681 | `[733]` | 赌上性命的恋爱转播（转播开始） | `cleaned` | `l1_baseline` | 96.9% | 0.0 | +26 → **+26** | All deterministic & acoustic sync gates passed |
| EP0682 | `[734]` | 赌上性命的恋爱转播（穷途末路） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0683 | `[735]` | 赌上性命的恋爱转播（冲入现场） | `cleaned` | `l1_baseline` | 96.5% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0684 | `[736]` | 泡沫、热气、烟（上集） | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0685 | `[737]` | 泡沫、热气、烟（下集） | `cleaned` | `l1_baseline` | 95.8% | 0.3 | +7 → **+7** | All deterministic & acoustic sync gates passed |
| EP0686 | `[738]` | 安装计时炸弹的车 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0687 | `[739]` | 无人能解的冰之陷阱 | `cleaned` | `l1_baseline` | 96.9% | 0.6 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0688 | `[740]` | 高木刑事捡到3000万日圆 | `cleaned` | `alg2_dsp_dp` | 96.9% | 12.2 | +120 → **-1** | All deterministic & acoustic sync gates passed |
| EP0689 | `[741]` | 委托人送来的留言 | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0690 | `[742]` | 工藤优作的未解决事件（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0691 | `[743]` | 工藤优作的未解决事件（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.5 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0692 | `[744]` | 隅田川夜樱路线（上集） | `cleaned` | `l1_baseline` | 96.8% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0693 | `[745]` | 隅田川夜樱路线（下集） | `cleaned` | `l1_baseline` | 96.7% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0694 | `[746]` | 老店消失的日式甜点 | `cleaned` | `l1_baseline` | 96.8% | 1.1 | +10 → **+10** | All deterministic & acoustic sync gates passed |
| EP0695 | `[747]` | 葡萄园、玫瑰花 | `cleaned` | `l1_baseline` | 96.9% | 1.4 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0696 | `[748]` | 花圃破坏者的阴谋 | `cleaned` | `alg2_dsp_dp` | 96.9% | 2.6 | -273 → **-1** | All deterministic & acoustic sync gates passed |
| EP0697 | `[749]` | 女校学园的窗户 | `cleaned` | `l1_baseline` | 96.9% | 2.4 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0698 | `[750]` | 怎么可能！幽浮坠落事件 | `cleaned` | `alg2_dsp_dp` | 96.9% | 2.5 | +120 → **+1** | All deterministic & acoustic sync gates passed |
| EP0699 | `[751]` | 迫近灰原秘密的黑影（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.5 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0700 | `[752]` | 迫近灰原秘密的黑影（下集） | `cleaned` | `l1_baseline` | 95.6% | 0.2 | +10 → **+10** | All deterministic & acoustic sync gates passed |
| EP0701 | `[753]` | 漆黑的神秘列车（发车） | `cleaned` | `l1_baseline` | 96.8% | 0.4 | +7 → **+7** | All deterministic & acoustic sync gates passed |
| EP0702 | `[754]` | 漆黑的神秘列车（隧道） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0703 | `[755]` | 漆黑的神秘列车（交叉） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0704 | `[756]` | 漆黑的神秘列车（终点） | `cleaned` | `l1_baseline` | 96.7% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0705 | `[757]` | 密室中的柯南 | `cleaned` | `alg2_dsp_dp` | 97.8% | 0.3 | +95 → **+1** | All deterministic & acoustic sync gates passed |
| EP0706 | `[758]` | 揭开谜底的波本 | `cleaned` | `l1_baseline` | 95.7% | 0.4 | +9 → **+9** | All deterministic & acoustic sync gates passed |
| EP0707 | `[759]` | 被陷害的名侦探 | `cleaned` | `l1_baseline` | 96.9% | 7.6 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0708 | `[760]` | 缓慢坠落的男子 | `cleaned` | `l1_baseline` | 95.7% | 0.2 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0709 | `[761]` | 不明冲击事件 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0710 | `[762]` | 大家都看见了（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +10 → **+10** | All deterministic & acoustic sync gates passed |
| EP0711 | `[763]` | 大家都看见了（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | -22 → **-22** | All deterministic & acoustic sync gates passed |
| EP0712 | `[764]` | 服部平次、吸血鬼馆（一） | `cleaned` | `l1_baseline` | 97.8% | 0.3 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0713 | `[765]` | 服部平次、吸血鬼馆（二） | `cleaned` | `l1_baseline` | 97.8% | 0.4 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0714 | `[766]` | 服部平次、吸血鬼馆（三） | `cleaned` | `l1_baseline` | 97.8% | 0.5 | -25 → **-25** | All deterministic & acoustic sync gates passed |
| EP0715 | `[767]` | 服部平次、吸血鬼馆（四） | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +8 → **+8** | All deterministic & acoustic sync gates passed |
| EP0716 | `[768]` | 能面宅邸中跳舞的鬼（上集） | `cleaned` | `l1_baseline` | 97.8% | 27.8 | +31 → **+31** | All deterministic & acoustic sync gates passed |
| EP0717 | `[769]` | 能面宅邸中跳舞的鬼（下集） | `cleaned` | `l1_baseline` | 95.8% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0718 | `[770]` | 恶魔的循环 | `cleaned` | `alg2_dsp_dp` | 96.5% | 0.3 | +69 → **+1** | All deterministic & acoustic sync gates passed |
| EP0719 | `[771]` | 白金票券骚动记 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0720 | `[772]` | 火与水的神秘旅行（阿苏篇） | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.5 | +106 → **-1** | All deterministic & acoustic sync gates passed |
| EP0721 | `[773]` | 火与水的神秘旅行（熊本篇） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +7 → **+7** | All deterministic & acoustic sync gates passed |
| EP0722 | `[774]` | 又甜又冷的宅急便（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.2 | +7 → **+7** | All deterministic & acoustic sync gates passed |
| EP0723 | `[775]` | 又甜又冷的宅急便（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0725 | `[777]` | 怪盗基德、赤面人鱼（下集） | `cleaned` | `l1_baseline` | 96.5% | 4.3 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0726 | `[778]` | 幸福讯息招来不幸 | `cleaned` | `l1_baseline` | 96.9% | 1.0 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0727 | `[779]` | 装满水果的宝箱（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.9 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0728 | `[780]` | 装满水果的宝箱（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.8 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0729 | `[781]` | 钻石、电影、大明星 | `cleaned` | `l1_baseline` | 96.8% | 0.9 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0730 | `[782]` | 太过完美的模型作品 | `cleaned` | `l1_baseline` | 97.0% | 0.8 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0731 | `[783]` | 现场的邻居是前男友（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.8 | +22 → **+22** | All deterministic & acoustic sync gates passed |
| EP0732 | `[784]` | 现场的邻居是前男友（下集） | `cleaned` | `l1_baseline` | 96.9% | 1.0 | +32 → **+32** | All deterministic & acoustic sync gates passed |
| EP0733 | `[785]` | 喜宴、2声枪声 | `cleaned` | `l1_baseline` | 97.8% | 1.4 | +27 → **+27** | All deterministic & acoustic sync gates passed |
| EP0734 | `[786, 787]` | 茱蒂的回忆、赏花的陷阱（1小时特别版） | `cleaned` | `l1_baseline` | 87.4% | 0.6 | -45 → **-45** | All deterministic & acoustic sync gates passed |
| EP0735 | `[788]` | 有暗号的邀请函 | `cleaned` | `l1_baseline` | 96.9% | 1.4 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0736 | `[789]` | 毛利小五郎像的秘密 | `cleaned` | `l1_baseline` | 96.9% | 1.2 | -1 → **-1** | All deterministic & acoustic sync gates passed |
| EP0737 | `[790]` | 充满疑惑的步道 | `cleaned` | `l1_baseline` | 96.9% | 0.9 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0738 | `[791]` | 小五郎在BAR（上集） | `cleaned` | `l1_baseline` | 97.8% | 0.8 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0739 | `[792]` | 小五郎在BAR（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.8 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0740 | `[793]` | 小兰也昏倒的浴室（上集） | `cleaned` | `l1_baseline` | 98.1% | 0.8 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0741 | `[794]` | 小兰也昏倒的浴室（下集） | `cleaned` | `l1_baseline` | 96.9% | 1.0 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0742 | `[795]` | 与J联盟球员的约定 | `cleaned` | `l1_baseline` | 97.0% | 1.0 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0743 | `[796]` | 2次的巧合 | `cleaned` | `l1_baseline` | 97.0% | 1.4 | -35 → **-35** | All deterministic & acoustic sync gates passed |
| EP0744 | `[797]` | 嫌疑犯是京极真（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.8 | +0 → **+0** | All deterministic & acoustic sync gates passed |
| EP0745 | `[798]` | 嫌疑犯是京极真（下集） | `cleaned` | `l1_baseline` | 97.0% | 0.8 | -0 → **-0** | All deterministic & acoustic sync gates passed |
| EP0746 | `[799]` | 怪盗基德VS京极真（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.7 | -13 → **-13** | All deterministic & acoustic sync gates passed |
| EP0747 | `[800]` | 怪盗基德VS京极真（下集） | `cleaned` | `l1_baseline` | 96.4% | 0.8 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0748 | `[801]` | 总局刑警恋爱物语（表白） | `cleaned` | `l1_baseline` | 97.3% | 0.8 | +1 → **+1** | All deterministic & acoustic sync gates passed |
| EP0749 | `[802]` | 总局刑警恋爱物语（真相） | `cleaned` | `l1_baseline` | 96.9% | 0.8 | -15 → **-15** | All deterministic & acoustic sync gates passed |
| EP0750 | `[803]` | 被大海背叛的男子 | `cleaned` | `l1_baseline` | 96.6% | 0.6 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0751 | `[804]` | 招财三毛猫事件（上集） | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0752 | `[805]` | 招财三毛猫事件（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0753 | `[806]` | 分租房的死角 | `cleaned` | `l1_baseline` | 97.0% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0754 | `[807]` | 红衣女的惨剧（水蒸气） | `cleaned` | `l1_baseline` | 97.0% | 0.5 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0755 | `[808]` | 红衣女的惨剧（恶灵） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0756 | `[809]` | 红衣女的惨剧（报仇） | `cleaned` | `l1_baseline` | 95.7% | 0.2 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0757 | `[810]` | 自首的搞笑艺人（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0758 | `[811]` | 自首的搞笑艺人（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.4 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0759 | `[812]` | 意外结果的爱情小说（上集） | `cleaned` | `l1_baseline` | 96.8% | 0.5 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0760 | `[813]` | 意外结果的爱情小说（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.4 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0761 | `[814]` | 加贺百万石推理之旅（金泽篇） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0762 | `[815]` | 加贺百万石推理之旅（加贺温泉篇） | `cleaned` | `l1_baseline` | 99.9% | 0.1 | +6 → **+6** | All deterministic & acoustic sync gates passed |
| EP0763 | `[816]` | 柯南与平次 恋爱的暗号（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.1 | +10 → **+10** | All deterministic & acoustic sync gates passed |
| EP0764 | `[817]` | 柯南与平次 恋爱的暗号（下集） | `cleaned` | `l1_baseline` | 96.8% | 0.2 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0765 | `[818]` | 堤无津川风筝事件（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0766 | `[819]` | 堤无津川风筝事件（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.5 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0767 | `[820]` | 消失在风雪中的恋人 | `cleaned` | `l1_baseline` | 97.9% | 0.1 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0768 | `[821]` | 灰原哀监禁事件 | `cleaned` | `l1_baseline` | 95.7% | 0.5 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0769 | `[822]` | 麻烦的急救患者 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0770 | `[823]` | 气氛僵硬的茶会（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0771 | `[824]` | 气氛僵硬的茶会（下集） | `cleaned` | `l1_baseline` | 96.9% | 0.1 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0772 | `[825]` | 工藤新一水族馆事件（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0773 | `[826]` | 工藤新一水族馆事件（下集） | `cleaned` | `l1_baseline` | 95.8% | 0.3 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0774 | `[827]` | 消失的蒙克呐喊 | `cleaned` | `l1_baseline` | 96.9% | 0.3 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0775 | `[828]` | 受人操控的名侦探（上集） | `cleaned` | `l1_baseline` | 97.9% | 0.3 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0776 | `[829]` | 受人操控的名侦探（下集） | `cleaned` | `l1_baseline` | 97.9% | 0.0 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0777 | `[830]` | 少年侦探团VS老人侦探团 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0778 | `[831]` | 天使消失的海市蜃楼 | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0779 | `[832]` | 绯色的序章 | `cleaned` | `alg2_dsp_dp` | 97.9% | 0.4 | +63 → **+1** | All deterministic & acoustic sync gates passed |
| EP0780 | `[833]` | 绯色的追求 | `cleaned` | `l1_baseline` | 97.0% | 0.2 | +5 → **+5** | All deterministic & acoustic sync gates passed |
| EP0781 | `[834]` | 绯色的交错 | `cleaned` | `l1_baseline` | 96.5% | 0.2 | +3 → **+3** | All deterministic & acoustic sync gates passed |
| EP0782 | `[835]` | 绯色的归还 | `cleaned` | `l1_baseline` | 96.9% | 0.2 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0783 | `[836]` | 绯色的真相 | `cleaned` | `l1_baseline` | 97.9% | 0.2 | +4 → **+4** | All deterministic & acoustic sync gates passed |
| EP0784 | `[837]` | 欢迎来到织女俱乐部 | `cleaned` | `l1_baseline` | 97.9% | 0.0 | +2 → **+2** | All deterministic & acoustic sync gates passed |
| EP0785 | `[838]` | 太阁恋爱的名人战（上集） | `cleaned` | `l1_baseline` | 97.5% | 0.3 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0786 | `[839]` | 太阁恋爱的名人战（下集） | `cleaned` | `l1_baseline` | 97.4% | 0.3 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0787 | `[840]` | 沉入盛夏游泳池的谜团（上集） | `cleaned` | `l1_baseline` | 97.4% | 0.1 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0788 | `[841]` | 沉入盛夏游泳池的谜团（下集） | `cleaned` | `l1_baseline` | 96.5% | 0.6 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0789 | `[842]` | 女王陛下的气象预报 | `cleaned` | `l1_baseline` | 97.4% | 0.3 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0790 | `[843]` | 米花宝 出血大降价 | `cleaned` | `alg2_dsp_dp` | 95.9% | 0.2 | +89 → **+4** | All deterministic & acoustic sync gates passed |
| EP0791 | `[844]` | 高木刑警，戴着手铐逃走 | `cleaned` | `l1_baseline` | 96.5% | 0.3 | +14 → **+14** | All deterministic & acoustic sync gates passed |
| EP0792 | `[845]` | 三个第一发现者（上集） | `cleaned` | `l1_baseline` | 97.4% | 0.6 | +15 → **+15** | All deterministic & acoustic sync gates passed |
| EP0793 | `[846]` | 三个第一发现者（下集） | `cleaned` | `l1_baseline` | 96.4% | 0.3 | +13 → **+13** | All deterministic & acoustic sync gates passed |
| EP0794 | `[847]` | 保镖毛利小五郎 | `cleaned` | `l1_baseline` | 97.4% | 0.1 | +12 → **+12** | All deterministic & acoustic sync gates passed |
| EP0795 | `[848]` | 年轻太太消失的秘密 | `cleaned` | `l1_baseline` | 97.4% | 0.3 | +20 → **+20** | All deterministic & acoustic sync gates passed |
| EP0796 | `[849]` | 鸳鸯夫妻的策略 | `cleaned` | `l1_baseline` | 96.5% | 0.3 | +23 → **+23** | All deterministic & acoustic sync gates passed |
| EP0797 | `[850]` | 白日梦少女的糊涂推理 | `cleaned` | `alg2_dsp_dp` | 96.4% | 0.3 | +79 → **-0** | All deterministic & acoustic sync gates passed |
| EP0798 | `[851]` | 移动的目标 | `cleaned` | `alg2_dsp_dp` | 97.5% | 0.3 | +88 → **+1** | All deterministic & acoustic sync gates passed |
| EP0799 | `[852]` | 侦探团的密室推理之战 | `cleaned` | `l1_baseline` | 97.4% | 0.3 | +41 → **+41** | All deterministic & acoustic sync gates passed |
| EP0800 | `[853]` | 追逐1亿日圆的去向 | `cleaned` | `l1_baseline` | 97.4% | 0.2 | -19 → **-19** | All deterministic & acoustic sync gates passed |

