# 期货日频 Feature

仅包含普通期货合约；每个字段按“字段.day/合约.bin”保存，数值为 little-endian float32，首个数值是日历起始索引。

- pre_close：Tushare 提供的前收盘价。
- pre_settle：Tushare 提供的前结算价。
- open：原始合约日开盘价。
- high：原始合约日最高价。
- low：原始合约日最低价。
- close：原始合约日收盘价；无成交时可能缺失。
- settle：合约当日结算价。
- change1：收盘价减昨结算价，价格差而非百分比。
- change2：结算价减昨结算价，价格差而非百分比。
- volume：Tushare vol，单位手；未转换为股票股数。
- amount：成交金额，单位万元。
- oi：持仓量，单位手。
- oi_chg：持仓量变化，单位手。
- change：由 close / pre_settle - 1 派生，零分母或缺失保留空值。
- factor：人工填充的单位因子 1，仅表示未复权，不代表期货连续合约复权。

缺失值使用 NaN，不前向填充。数据来自 Tushare 原始合约日线；未构造主力连续合约或跨合约复权序列。
