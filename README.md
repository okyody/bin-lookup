# bin-lookup

银行卡 BIN/IIN 多源查询与反查工具。把 7 个 BIN 查询源合成一个 CLI：免密钥源开箱即用，商业 API 配好环境变量即自动并入；多源结果做归一化、一致性比对和冲突提示，并支持按国家 / 银行 / 卡组织反查卡段。

既可作为命令行工具直接使用，也可作为 AI agent 技能（`SKILL.md`）加载。

## 功能

- **单个查询**：输入 6–8 位卡号前缀，返回卡组织、卡类型、发卡行、发卡国家与币种、预付/商业卡标记、卡等级、3DS 支持（Adyen）
- **多源交叉验证**：binlist.net、binlist.io 开放数据、HandyAPI、NeutrinoAPI、API Ninjas、APIVerve、Adyen BinLookup，字段冲突时明确标注各来源说法
- **批量核验**：一串卡段批量查询，输出 CSV/JSON
- **反查卡段**：按国家、银行、卡组织、类型反查发行了哪些卡段（基于 37 万+ 条开放数据集）
- **卡商话术核验**：核实「美国原生卡 / 实体银行 / 非预付 / 虚拟卡」等说法
- **本地缓存**：SQLite 缓存查询结果与开放数据集，离线可用

## 快速开始

仅用 Python 标准库，Python 3.8+，零依赖。

```bash
# 首次使用同步开放数据集（约 27 MB）
python3 scripts/binlookup.py sync

# 查单个 BIN
python3 scripts/binlookup.py lookup 45717300

# JSON 输出
python3 scripts/binlookup.py lookup 45717300 --json

# 批量查询
python3 scripts/binlookup.py batch bins.txt -o result.csv

# 反查：美国 Visa 预付卡段
python3 scripts/binlookup.py reverse --country US --brand visa --prepaid --limit 20

# 反查某银行
python3 scripts/binlookup.py reverse --country CN --bank "ICBC" --type debit

# 查看各来源与配额状态
python3 scripts/binlookup.py sources
```

Windows 用 `python` 代替 `python3`。

## 数据源

| 来源 | 类型 | 密钥/配置 | 说明 |
| --- | --- | --- | --- |
| binlist.net | 免密钥 | 无 | 6–8 位，免费 5 次/小时，结果缓存 30 天 |
| binlist.io 开放库 | 本地数据 | `sync` 一次 | 37 万+ 条 6 位卡段，支持反查，CC-BY-4.0 |
| HandyAPI | 免密钥 | 无 | 补充交叉验证源，支持 6–10 位 |
| FraudLabs Pro | 网页人工 | 无 | 脚本不直连，给出人工查询链接 |
| NeutrinoAPI | 需密钥 | `NEUTRINO_USER_ID` + `NEUTRINO_API_KEY` | 约 250 万条 BIN |
| API Ninjas | 需密钥 | `API_NINJAS_KEY` | 含 `virtual`/`prepaid` 标签 |
| APIVerve | 需密钥 | `APIVERVE_KEY` | 免费额度 |
| Adyen BinLookup | 需密钥 | `ADYEN_API_KEY` + `ADYEN_MERCHANT_ACCOUNT` | 3DS1/3DS2 支持与卡段区间 |

未配置密钥的来源自动跳过，不影响其他来源。各接口字段与限额详见 [`references/sources.md`](references/sources.md)。

## 安全红线

- 只接受 **6–11 位** BIN/IIN 前缀（建议 6–8 位）。12 位及以上的数字串一律拒绝、不回显、不写入文件。
- 不索取、不记录有效期、CVV、持卡人姓名、账单地址。
- 仅用于卡段识别、发卡行核验、反查、3DS 判断等正当用途；不得用于试卡、盗刷或绕过支付风控。

## 数据目录

默认 `~/.binlookup/binlookup.db`（SQLite），可用环境变量 `BINLOOKUP_HOME` 改写。

## 致谢

开放数据集来自 [binlist.io](https://binlist.io)，CC-BY-4.0。
