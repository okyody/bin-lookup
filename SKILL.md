---
name: bin-lookup
description: 银行卡 BIN/IIN 多源查询与反查工具。当用户想查卡头、查 BIN、输入 6-8 位卡号前缀问发卡行/卡组织/卡类型/发卡国家，批量核验一串卡段，反查某国家或某银行发行了哪些卡段，核实“美国原生卡/实体银行/非预付/虚拟卡”等卡商说法，或查卡段是否支持 3DS 时使用。整合 binlist.net、binlist.io 开放数据、HandyAPI、NeutrinoAPI、API Ninjas、APIVerve、Adyen BinLookup，并给出 FraudLabs Pro 人工查询入口。只接受 6-11 位前缀，绝不接收完整卡号、有效期或 CVV。
agent_created: true
---

# 银行卡 BIN 多源查询

把 7 个银行卡 BIN 查询工具合成一个 CLI：免密钥源开箱即用，商业 API 配好环境变量即自动并入，多源结果做归一化、一致性比对和冲突提示，并支持按国家/银行/卡组织反查卡段。

## 安全红线（先读）

- 只处理 **6–11 位** BIN/IIN 前缀（实际查询建议 6–8 位）。任何 12 位及以上的数字串一律不接收、不回显、不写入文件；用户粘贴完整卡号时，要求其自行截取前 6–8 位后重试。
- 不索取、不记录、不转述有效期、CVV、持卡人姓名、账单地址。
- 仅用于卡段识别、发卡行核验、反查、3DS 支持判断等正当用途；不得用于试卡、盗刷、绕过支付风控或核验来源不明的卡号。
- 输出只描述卡段元数据，不对持卡人做画像或信用判断。

## 工具位置与运行

- 脚本：`scripts/binlookup.py`（仅用 Python 标准库，Python 3.8+；Windows 用 `python`，macOS/Linux 用 `python3`）。下文命令省略前缀，实际执行时为：
  `python "<本技能目录>/scripts/binlookup.py" <子命令>`
- 数据目录：`~/.binlookup/binlookup.db`（SQLite：开放数据集 + 查询缓存 + binlist.net 配额记录），可用环境变量 `BINLOOKUP_HOME` 改写。
- 首次使用先同步一次开放数据集（约 27 MB，10–20 秒）：
  `sync`；离线环境可先手动下载 CSV 再 `sync --file <csv路径>`。

## 命令速查

| 场景 | 命令 |
| --- | --- |
| 单个 BIN | `lookup 45717300` |
| JSON 输出 | `lookup 45717300 --json` |
| 只用本地库/缓存 | `lookup 45717300 --no-network` 或 `--sources local` |
| 指定来源 | `lookup 45717300 --sources binlist,handyapi,local` |
| 强制重新请求 | `lookup 45717300 --refresh`（慎用于 binlist.net） |
| 批量查询 | `batch bins.txt -o result.csv`（`batch -` 读标准输入；`-o result.json` 输出完整 JSON） |
| 反查卡段 | `reverse --country US --brand visa --prepaid --limit 20` |
| 反查某银行 | `reverse --country CN --bank "ICBC" --type debit` |
| 反查前缀 | `reverse --prefix 6222` |
| 来源与配额状态 | `sources`（`--json` 可选） |
| 更新开放库 | `sync` |
| 输入预检 | `validate 4571-7300` |

`--sources` 可用值：`binlist`（binlist.net）、`local`（binlist.io 开放库）、`fraudlabspro`、`handyapi`、`neutrino`、`api_ninjas`、`apiverve`、`adyen`。别名如 `binlist.net`、`binlist.io`、`ninjas`、`flp` 也可识别。

## 查询流程

1. 从用户消息中提取 6–11 位数字前缀。若用户粘贴的是完整卡号，**不要执行查询**，直接回复：出于安全只接受卡号前 6–8 位，请截取后重试。
2. 运行 `lookup <bin>`（需要结构化处理或写入报告时加 `--json`）。
3. 用中文简报：卡组织（含产品品牌）、卡类型、发卡行、发卡国家与币种、预付/商业卡标记、卡等级、3DS（仅 Adyen 可用时）、命中来源数。
4. 看到 `[冲突]` 字段时，说明各来源分别返回什么，按“实时源优先（binlist.net / 商业 API）> 本地开放库”的口径给结论，并建议用 8 位 BIN 复核。
5. 若所有来源都未命中或失败，逐条读「来源明细」的原因（未配置密钥 / 限流 / 离线 / 无记录），按降级策略处理，**不要编造发卡行或卡类型**。
6. 批量场景（用户给出一串卡头，例如核对卡商发来的卡段清单）：写入临时 txt（每行一个 BIN，可带逗号备注），运行 `batch <file> -o <out.csv>`，回复摘要表格 + 冲突项 + 输出文件路径。

## 结果解读规则

- **一致性**：多源一致的字段可直接陈述；只有单一来源命中时注明来源，例如“仅本地开放库命中”。
- **6 位 vs 8 位**：Visa/Mastercard 自 2022 年起启用 8 位 IIN。用户只给 6 位且结果来自本地库时，提示“本地开放库仅收录 6 位卡段，若为新卡请提供前 8 位重查”。
- **本地开放库**（binlist.io 数据集）：只含 6 位卡段且可能滞后；输入 8 位时会回退到 6 位前缀并在明细中标注“按前 6 位 xxxxxx 匹配”。
- **卡商话术核验**（逐项对照字段，不要替卡商背书）：
  - 发卡国是否等于声称的国家 → 看 `country` / `country_code`。
  - “非预付” → 看 `prepaid`：`true` 为预付；`null` 表示来源未标注，**不能**当作“非预付”。
  - “虚拟卡” → 仅当 API Ninjas 的 `categories` 含 `virtual`，或发卡行名称带 VIRTUAL 字样时可提示；否则说“来源未标注”。
  - “实体银行发行” → 看 `issuer` 是否为具名银行；发卡行为空或为金融科技/发卡机构名称时提示可能为联名或虚拟卡项目。
  - “支持 ChatGPT / Gemini 等订阅” → 任何 BIN 工具都无法保证，只能建议小额实测，不要给“必过”结论。
- **3DS**：只有配置了 Adyen 才会出现 `3DS1 支持 / 3DS2 支持` 与卡段区间，其余情况不要猜测。
- **商业卡 / 卡等级 / 预付标记**：来自各源的 `category`、`is-prepaid`、`is-commercial`、`categories` 字段；不同源用词不同（如 DANKORT、Classic、PERSONAL），并列展示即可。

## 数据源与密钥

| 来源 | 类型 | 密钥/配置 | 说明 |
| --- | --- | --- | --- |
| binlist.net | 免密钥 | 无 | 6–8 位，免费 **5 次/小时**（突发 5），结果缓存 30 天 |
| binlist.io 开放库 | 本地数据 | `sync` 一次 | 37 万+ 条 6 位卡段，支持反查，CC-BY-4.0 |
| FraudLabs Pro | 网页人工 | 无 | 网页带 Turnstile 人机校验，脚本不直连；给用户链接自行打开 |
| HandyAPI | 免密钥 | 无 | 补充交叉验证源，支持 6–10 位 |
| NeutrinoAPI | 需密钥 | `NEUTRINO_USER_ID` + `NEUTRINO_API_KEY` | 约 250 万条 BIN，6/8/10 位 |
| API Ninjas | 需密钥 | `API_NINJAS_KEY` | BIN API v2，含 `virtual`/`prepaid` 等标签 |
| APIVerve | 需密钥 | `APIVERVE_KEY` | 免费额度，字段随套餐变化 |
| Adyen BinLookup | 需密钥 | `ADYEN_API_KEY` + `ADYEN_MERCHANT_ACCOUNT`（可选 `ADYEN_ENV=live`） | 3DS1/3DS2 支持与卡段区间 |

- 未配置密钥的来源会显示 `[跳过] 未配置密钥（需 …）`，不影响其他来源。
- FraudLabs Pro 人工查询：`https://www.fraudlabspro.com/credit-card-bin-or-iin-lookup?bin=<bin>`（`--sources fraudlabspro` 会在明细里给出带 BIN 的链接）。
- 各接口字段、限额与密钥申请入口详见 `references/sources.md`。

## 降级策略

- **binlist.net 返回 429 / 本地配额用尽**：自动改用 HandyAPI + 本地库；提示用户约 1 小时后自动恢复。不要用 `--refresh` 反复打它。
- **无网络**：`--no-network` 使用缓存与本地库；本地库未同步时先 `sync --file` 离线导入。
- **所有来源都无记录**：明确说“未收录该卡段”，建议改用 8 位 BIN、稍后重试，或人工查 binlist.io / FraudLabs Pro 网页。
- **商业 API 401/403**：密钥无效或无权限，提示检查对应环境变量，不要循环重试。
- **缓存**：`ok` 与 `not_found` 结果缓存 30 天（`--ttl` 可调）；错误与限流结果不缓存。`--no-cache` 既不读也不写缓存。

## 输出约定

- 默认输出中文文本；`--json` 结构为 `{bin, queried_at, summary, sources}`，`summary` 含各字段的 `value/agree/differ/conflict`。
- 批量查询用 `-o` 落盘（`.csv` 或 `.json`），回复中给摘要表格、冲突项与文件路径。
- 引用开放数据集时保留署名：binlist.io open dataset，CC-BY-4.0。

## 参考文件

- `references/sources.md`：8 个来源的接口地址、认证方式、请求/响应字段、限额、字段归一化映射与常见报错。
