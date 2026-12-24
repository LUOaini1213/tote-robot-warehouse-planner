# 订单数据

来源：Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. <https://doi.org/10.24432/C5CG6D>
许可：CC BY 4.0（<https://creativecommons.org/licenses/by/4.0/>）。本文件夹是整理后的版本，同样按 CC BY 4.0 使用。

改动：去掉重复的行、取消的订单、不是商品的行（邮费、手续费、调整）、数量或单价不是正数的行；同一张发票里同一种商品的几行合成一行。每条规则去掉多少行写在 `cleaning.json`。做法见 `scripts/fetch_data.py`。

| 文件 | 内容 |
|---|---|
| `orders.csv.gz` | 订单序号、发票号、发票时间（到分钟） |
| `lines.csv.gz` | 订单序号、商品序号、件数 |
| `skus.csv` | 商品序号、商品代码、商品名 |

没有保留客户编号、国家和单价。
