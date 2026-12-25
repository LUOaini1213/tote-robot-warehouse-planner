# 料箱机器人仓，值不值得上？

拿一家英国批发零售商两年的真实订单（公开数据），算出料箱机器人仓要几台机器人、占多大地方、几年回本，并画成图纸、做成能自己改数的测算表和网页。
结果是能做、但不划算：在电脑仿真里，7 台机器人、2 个拣货台让第一年 95.3% 的日子按时做完（第二年只有 92.1%，没到 95% 的目标），可是要 22 年才回本，所以不建议买；人工本来就拣得慢（一小时不到 57 行）的仓，才可能 5 年内回本。
最大的局限：设备价钱和商品大小查不到公开数据，是假设的，只给了范围；拿到真实报价后要重算。

打开[在线网页](https://luoaini1213.github.io/tote-robot-warehouse-planner/)，或者下载后双击 [`index.html`](index.html)，不用联网：可以看机器人怎么干完最忙的一小时，也可以换成自己的数算一算。

![网页截图](docs/img/page_desktop.png)

手机上也能看，见[手机截图](docs/img/page_mobile.png)。

| 想看什么 | 在哪里 |
|---|---|
| 给客户的方案书，两页 | [中文](docs/proposal_zh.pdf)，[英文](docs/proposal_en.pdf) |
| 平面图 | [PDF](drawings/layout.pdf)，[DXF](drawings/layout.dxf)（CAD 软件用的格式） |
| 能改数的测算表 | [Excel](tool/robot_warehouse_calculator.xlsx) |
| 给销售用的产品要点；市场观察 | [要点](docs/sales_sheet_zh.pdf)，[市场](docs/market_note_zh.pdf) |
| 每个参数从哪来 | [参数](config/params.json)，[网址和查看日期](data/sources.csv) |
| 算之前定好的评价办法 | [设计说明](docs/design_zh.md) |

料箱机器人是能升降取箱、一次背几个料箱的小车。它把料箱从货架送到拣货台，人站着拣，不用走路。下面说的「订单行」，是订单里的每一种商品算一行。

## 结论

1. **做得到。** 要 7 台机器人、2 个拣货台、2 个充电桩、6,300 个料箱位，占地 743 平方米，比人工仓少 34%。把第一年每一天的真实订单放进仿真跑一遍，95.3% 的日子能把 16 点前到的订单在 18 点前拣完。
2. **不划算。** 一次投入约 53.5 万英镑（约 487 万元）。每年省下人工和租金 5.6 万英镑，其中 3.2 万又花在维护、软件和电费上，净省 2.4 万。22 年才回本，而设备按 8 年算。
3. **原因是机器人有一半时间闲着。** 设备要按忙日买，算下来全年只有 49% 的时间在干活（排队等的时间也算在内）：一台机器人一直有活时一小时能搬约 68 箱，全年摊下来只搬 24 箱（平常单少，一趟也背不满）。而这家客户一张订单有很多行，人推着车一小时也能拣 123 行，走的冤枉路不多。
4. **光靠单量变大不够。** 单量涨到 3 倍，机器人要从 7 台加到 27 台；仓也变大，人工多走路，一小时从 123 行慢到 106 行。这时约 15 年回本，还是超过 8 年。真正管用的是：人工一小时只能拣 60 行左右（仓大、走路多），再加上开两班，这时约 4.1 年回本。
5. **先做便宜的。** 把热销商品放到离起点近的通道，和随便放比，同样的人一小时多拣 9%，一年省约 0.6 万英镑（没有扣掉每月调整货位的工时）。

## 订单长什么样

| 第一年，299 个营业日 | 平均 | 95% 的日子（小时）不超过 | 最忙 |
|---|---:|---:|---:|
| 一天多少张订单 | 63 | 107 | 135 |
| 一天多少订单行 | 1,548 | 2,920 | 3,687 |
| 一小时多少订单行 | 150 | 424 | 1,680 |

- 早上 8 点开门；18 点以后来的订单，算到下一个营业日。
- 一张订单平均 24 行，一行 7.1 件；卖得最好的两成商品占 67% 的订单行；平均每天补 183 个料箱。
- 一行 60 件以上的走整箱区，不算在内：占 2.5% 的行、42% 的件数。

**按哪个高峰买设备？** 不按最忙的一小时，按「忙日里来得及做完的速度」。先算出每一天要多快才赶得上，再取 95% 的日子都不超过的那个数，是一小时 328 行（最后一箱从开始找货到拣完约要 20 分钟，也留出来了）。最忙的一小时来了 1,680 行，其中 95% 来自 8 张 150 行以上的大订单，晚一点拣完也不耽误发货。

| 按什么配 | 一小时多少行 | 机器人 | 拣货台 | 投资（万英镑） | 第一年按时做完的日子 |
|---|---:|---:|---:|---:|---:|
| 平均一小时 | 150 | 4 | 1 | 42.1 | 66.9% |
| 忙日平摊到 10 小时 | 292 | 7 | 2 | 53.5 | 95.3% |
| **忙日来得及做完的速度** | 328 | 7 | 2 | 53.5 | 95.3% |
| 95% 的小时都不超过的数 | 424 | 9 | 3 | 61.8 | 99.7% |
| 最忙的一小时 | 1,680 | 44 | 9 | 194.0 | 投资太大，没有算 |

## 三个方案

| | 基础 | 推荐 | 预留增长 |
|---|---:|---:|---:|
| 怎么定的 | 至少 80% 的日子按时做完 | 至少 95% | 单量 1.5 倍时至少 95% |
| 机器人 / 拣货台 / 充电桩 | 5 / 2 / 2 | 7 / 2 / 2 | 11 / 3 / 3 |
| 料箱位 | 6,300 | 6,300 | 7,560 |
| 占地（平方米） | 743 | 743 | 925 |
| 一次投入（万英镑） | 47.0 | 53.5 | 71.7 |
| 第一年按时做完的日子 | 83.6% | 95.3% | 100% |
| 第二年按时做完的日子 | 83.0% | 92.1% | 100% |
| 什么时候不够用 | 一天超过 1,729 行 | 一天超过 2,673 行 | 单量超过现在的 1.5 倍 |

每个方案都是「达标的配置里，8 年总花费最少的」。人工仓要 3 个人，按时做完的日子第一年是 100%，第二年 95.7%。

「不够用」的行数按第一年算：比这少的日子，那一年都赶上了。行数不多、大订单赶在截单前一起来，也会晚：第二年的 2010-12-07 只有 2,245 行，可是 1,400 行在 15 点到 16 点才来，推荐方案做到 18:20。

**第二年检验。** 方案定好以后，才打开第二年的订单；看了结果，没有再改方案。第二年平均每天多了 7% 的订单行，忙日要赶的速度快了 28%。推荐方案按时做完的日子是 92.1%，没有达到事先定的 95%。它只按第一年的单量配，没有余量：没赶上的 24 天里，有 20 天在单量大涨的 2011 年 9 月以后。预留增长方案在第二年是 100%，够用。

![平面布置图](drawings/layout.png)

## 和人工仓比

| 推荐方案，万英镑 | 机器人仓 | 人工仓（热销品放近处） |
|---|---:|---:|
| 每天付薪工时（小时） | 11.7 | 19.3 |
| 每年：人工 | 5.7 | 9.4 |
| 每年：租金 | 3.8 | 5.7 |
| 每年：维护和软件、电费 | 3.2 | 0 |
| **每年合计** | **12.7** | **15.1** |
| 一次投入 | 53.5 | 0（用现有的货架） |
| 8 年一共花 | 155.3 | 121.0 |

两边用同样的订单、同样的存货、同样的面积算法；打包、收货、整箱区两边一样，都没有算。人工一小时 123 行是仿真算的，折成付薪小时是 105 行，公开的行业参考是 80 到 120 行（S08）；拣货台一直有活时一小时 228 行，一个大小相近的真实项目设计值是 200 到 350 次（S09）。出处编号对应 [来源表](data/sources.csv)。

## 什么条件下才值得

别的都不变，只改一个数：

- 人工一小时拣不到 77 行，8 年内能回本；拣不到 57 行，5 年内能回本。
- 时薪从 12.71 英镑涨到 27 英镑，8 年内能回本。
- 晚上也开一班，4 台机器人就够，约 15 年回本，还是不够。
- 机器人降价帮助有限：一台要从 2.8 万英镑降到约 670 英镑，8 年内才回得了本。

把每个数在范围里从低到高逐个改一遍，影响最大的依次是：机器人单价、人工一小时拣几行、软件和对接的费用。没有哪一个单独改了就能翻盘。单量和班次不变，其余 38 个数一起随机变 4,000 次（离现在的值越近，抽中的机会越大），8 年内能回本的只占 0.5%；换成范围里每个值机会一样，也只占 2.8%。

## 怎么算的

1. **看数据。** 清洗订单，算每天、每小时、每单多少行，算每个月要放多少料箱（只用当时以前的销量）。`toteplan/demand.py`
2. **公式粗算。** 一趟走多远、取放几次、充多久电，算出一台机器人一小时搬几箱，再算台数、拣货台、场地和钱。`toteplan/planner.py`
3. **仿真核对。** 用 SimPy 把真实订单按真实时间放进来，每台机器人、每条巷道、每个拣货台都单独算：一条巷道一次只进一台，两单要同一个料箱要等，没电要去充。`toteplan/simulate.py`
4. **人工仓对照。** 人推车一趟拣 8 箱，按实际货位算走路。`toteplan/manual.py`
5. **输出。** 图纸、测算表、网页、方案书都从同一份结果生成，数字不手填。`toteplan/outputs.py`

22 个参数有公开出处或由公开数推算，33 个是假设，都给了范围。

## 查过什么

| 查什么 | 结果 |
|---|---|
| 仿真和排队论公式比，6 种情况 | 最多差 4.4%，事先定的标准是 5% |
| 粗算公式和仿真比，14 种没用来校准的配置 | 最多差 8.4%，标准是 15% |
| 订单进多少出多少、料箱送回多少、机器人的时间加起来 | 全部对得上 |
| 单量 2 倍、3 倍、5 倍，或者改成两班时，公式给的台数对不对 | 两班：都是 4 台，配 2 个充电桩（只配 1 个时只有 93.6%，不够）。单量 2 倍：公式 15 台，仿真要 16 台。3 倍：公式 24 台，仿真要 27 台。5 倍：公式 45 台，仿真要 57 台左右。单量越大公式少算得越多，所以测算表和网页只在 1 到 3 倍内能参考 |
| Excel 的公式和 Python 比，301 组输入，另有 20 组用 Excel 软件打开算；网页也比了 301 组 | 结果相同 |
| 图纸上的货架、机器人、拣货台、充电桩数一遍 | 和方案相同 |
| 换 4 组随机数再跑推荐方案 | 4 次都是 95.3% 的日子按时做完，没赶上的日子不完全一样 |
| 故意改坏 49 处代码 | 49 处被测试发现，共 101 个测试 |

## 没算进去的

- 商品的尺寸和重量数据里没有；一个料箱装 60 件是假设。
- 订单是 2009 到 2011 年的，时间用的是发票时间，不一定是客户下单的时间；人工、电价和租金用的是 2026 年的数。
- 省下的场地按能退租或者转租算。退不掉的话，每年只净省 0.5 万英镑，要 118 年才回本。
- 仿真没有算前面通道的拥挤、去充电的路和缺货，所以机器人在这里比实际快一点，实际多半更不划算。
- 16 点截单、18 点拣完是这里自己定的标准，换成客户真正的发货时间要重算。
- 只算了取箱高度 4 米的一类机器人。更高的省地更多，价钱和速度要另算。人工仓也没有考虑搭阁楼。
- 图纸没有核对消防、地面承重和净高。没有算贷款利息、涨价和旧设备残值。
- 人工速度是算出来的，不是现场量的。工时按干了多少活算，假设没活的时候人能去做别的（比如打包），两种仓一样。

## 重算

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Windows；其他系统用 .venv/bin/python
.venv/Scripts/python scripts/run_all.py                   # 重算全部，2 个进程约半小时（电脑忙时要一两个小时），中断了能接着跑
.venv/Scripts/python -m pytest                            # 测试，约一分钟
.venv/Scripts/python scripts/mutation_test.py             # 故意改坏代码，看测试能不能发现，约 10 分钟
node scripts/render.cjs                                   # 可选：重新打印 PDF 和截图，需要 Playwright
```

整理好的订单已经在 `data/orders/` 里，不用下载原始文件；想从头来，用 `scripts/fetch_data.py`。

## 数据和许可

订单：Chen, D. (2012). *Online Retail II*. UCI Machine Learning Repository. <https://doi.org/10.24432/C5CG6D>，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)；`data/orders/` 是清洗整理后的版本，同样按 CC BY 4.0 使用。代码是 MIT 许可。这是个人练习项目，用 AI 助手协助写代码和文字，结果都由程序算出并经过上面的检查；不是给任何公司做的，也不代表设备厂家的报价。

## English summary

This project takes two years of real orders from a UK wholesale and online retailer (UCI Online Retail II) and works out what a tote-robot warehouse would need: tote positions, robots, stations, chargers, floor plan, cost and payback, compared with people picking from shelves.

- **It works.** 7 robots and 2 picking stations finish the orders received by 16:00 before 18:00 on 95.3% of the days in year one, replayed with the real arrival times in a discrete-event simulation. On the second year, opened only after the plan was fixed, it is 92.1%. That misses the 95% target set beforehand: the plan has no spare capacity, and 20 of the 24 late days came after August 2011, when volume had grown. The larger plan copes (100%).
- **It does not pay here.** About £535k of investment (equipment prices are assumptions) against a net saving of £24k a year: 22 years. More volume alone is not enough: at three times the orders the plan needs 27 robots and still takes about 15 years.
- **When it would.** Manual picking below about 77 lines per working hour (payback within 8 years), better with a second shift.
- **Checks.** Queueing formulas (largest gap 4.4%), 301 input sets compared between Python, the Excel formulas and the web page, the drawing counted against the plan, 49 of 49 deliberately broken lines caught by 101 tests.
- **Limits.** No product sizes in the data, invoice times stand in for order times, equipment prices are assumed with ranges.

Open the [web page](https://luoaini1213.github.io/tote-robot-warehouse-planner/) for the replay and the calculator; the client proposal is in [English](docs/proposal_en.pdf) and [Chinese](docs/proposal_zh.pdf).
