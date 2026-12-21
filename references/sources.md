# 数据源与接口参考

本文件说明 `scripts/binlookup.py` 整合的 8 个来源：接口、认证、字段、限额、归一化方式与常见报错。只在排查来源问题或需要向用户解释来源差异时读取。

## 1. 来源总表

| id | 工具 | 类型 | 接口 | 认证 | 输入长度 | 限额 / 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| `binlist` | BINList（binlist.net） | 免密钥 | `GET https://lookup.binlist.net/{bin}` | 请求头 `Accept-Version: 3` | 6–8 位（超过 8 位时只取前 8 位） | 免费 5 次/小时、突发 5；超限返回 429 |
| `local` | BIN List（binlist.io 开放数据） | 本地 SQLite | 无网络请求 | 无 | 6 位卡段（8 位输入回退到 6 位前缀） | 约 37.5 万条；CC-BY-4.0；需 `sync` |
| `fraudlabspro` | FraudLabs Pro | 网页人工 | `https://www.fraudlabspro.com/credit-card-bin-or-iin-lookup?bin={bin}` | 无 | 6 或 8 位 | 页面有 Cloudflare Turnstile 人机校验 + 一次性 nonce，脚本不直连 |
| `handyapi` | HandyAPI（补充源，非推文所列） | 免密钥 | `GET https://data.handyapi.com/bin/{bin}` | 无 | 6–10 位 | 作为免密钥交叉验证源 |
| `neutrino` | NeutrinoAPI | 需密钥 | `POST https://neutrinoapi.net/bin-lookup` | 请求头 `User-ID` + `API-Key` | 6 / 8 / 10 位 | 约 250 万条 BIN |
| `api_ninjas` | API Ninjas | 需密钥 | `GET https://api.api-ninjas.com/v2/bin?bin={bin}` | 请求头 `X-Api-Key` | 6 或 8 位 | v2 返回数组；部分字段为付费档 |
| `apiverve` | APIVerve | 需密钥 | `GET https://api.apiverve.com/v1/binlookup?bin={bin}` | 请求头 `x-api-key` | 6–8 位 | 免费档只返回基础字段，高级字段为 null |
| `adyen` | Adyen BinLookup | 需密钥 | `POST https://checkout-test.adyen.com/v71/binLookup/get3dsAvailability`（live 为 `checkout-live.adyen.com`） | 请求头 `x-API-Key` + 商户号 | BIN 前缀 | 返回 3DS1/3DS2 支持与卡段区间；需 `ADYEN_MERCHANT_ACCOUNT` |

环境变量：

| 变量 | 用途 |
| --- | --- |
| `NEUTRINO_USER_ID`、`NEUTRINO_API_KEY` | NeutrinoAPI |
| `API_NINJAS_KEY` | API Ninjas |
| `APIVERVE_KEY` | APIVerve |
| `ADYEN_API_KEY`、`ADYEN_MERCHANT_ACCOUNT` | Adyen（`ADYEN_ENV=live` 切到生产环境，默认 `test`） |
| `BINLIST_HOURLY_LIMIT` | 覆盖 binlist.net 本地小时配额，默认 5 |
| `BINLOOKUP_HOME` | 覆盖数据目录，默认 `~/.binlookup` |

## 2. 各来源细节

### 2.1 binlist.net（`binlist`）

- 请求：`GET https://lookup.binlist.net/{bin}`，请求头 `Accept-Version: 3`。
- 成功 200 返回 JSON，例如：

```json
{
  "number": {"length": 16, "luhn": true},
  "scheme": "visa",
  "type": "debit",
  "brand": "Visa Classic/Dankort",
  "prepaid": false,
  "country": {"numeric": "208", "alpha2": "DK", "name": "Denmark", "currency": "DKK"},
  "bank": {"name": "Djurslands Bank A/S", "url": "www.djurslandsbank.dk", "phone": "...", "city": "..."}
}
```

- 404：未收录；400：BIN 无效或长度不支持；429：超过免费限额。
- 限额：5 次/小时 + 突发 5。脚本在本地记录每次实际请求时间（`quota_log` 表），达到上限直接跳过该源；收到 429 后写入 1 小时冷却（`source_state` 表）。
- 字段可为 `null`，表示“可能如此”，归一化时保持 `null`，不要当成 `false`。

### 2.2 binlist.io 开放数据（`local`）

- 数据来源：`https://raw.githubusercontent.com/venelinkochev/bin-list-data/master/bin-list-data.csv`（binlist.io 公开的精简数据集，约 27 MB，374,788 行，全部为 6 位卡段）。
- CSV 列：`BIN,Brand,Type,Category,Issuer,IssuerPhone,IssuerUrl,isoCode2,isoCode3,CountryName`。
- 许可：CC-BY-4.0，输出或二次分发时需署名 `binlist.io open dataset (github.com/venelinkochev/bin-list-data)`。
- `sync` 会把 CSV 导入 `~/.binlookup/binlookup.db` 的 `open_bins` 表并建索引；`sync --file <csv>` 可离线导入。
- 正向查询：先精确匹配；未命中且输入超过 6 位时，按 6→5… 逐级回退，命中后记录 `matched_prefix`（输出中显示“按前 6 位 xxxxxx 匹配”）。
- 反查（`reverse`）：支持 `--country`（ISO2 或英文国名）、`--brand`（映射为 `VISA%`、`MASTERCARD%`、`%UNION%` 等）、`--type`（DEBIT/CREDIT/CHARGE CARD）、`--bank`（发卡行 LIKE）、`--category`、`--prepaid`（category 含 PREPAID）、`--prefix`（BIN 前缀）。
- binlist.io 网站本身受 Cloudflare 保护，脚本不抓取网页，只用其公开数据集；网页端另有 `/country/<国家>/` 等反查页可给用户参考。

### 2.3 FraudLabs Pro（`fraudlabspro`，网页人工）

- 页面：`https://www.fraudlabspro.com/credit-card-bin-or-iin-lookup`，支持 `?bin=486333` 预填。
- 表单实际以 POST 提交，带一次性 `creditcardNonce` 与 Cloudflare Turnstile 字段，脚本提交会得到 “Security validation failed”，因此只提供链接，不尝试绕过。
- 返回内容为 Brand（Visa / Mastercard / China Union Pay 等）与 Card Type（Credit / Debit）两列，适合做 8 位卡段的快速人工交叉验证。
- 给用户的说法：打开链接 → 输入 8 位 BIN → 点 LOOKUP。

### 2.4 HandyAPI（`handyapi`，补充源）

- 请求：`GET https://data.handyapi.com/bin/{bin}`，无需密钥，支持 6–10 位。
- 返回：

```json
{"Status":"SUCCESS","Scheme":"VISA","Type":"DEBIT","Issuer":"DJURSLANDS BANK",
 "CardTier":"DANKORT","Country":{"A2":"DK","A3":"DNK","N3":"208","Name":"Denmark"},
 "Luhn":true}
```

- `Status` 不是 `SUCCESS` 视为未收录（通常为 `NOT FOUND`）。
- 归一化：`Scheme`→scheme，`Type`→type，`Issuer`→issuer，`CardTier`→category，`Country.A2/Name`→country_code/country。

### 2.5 NeutrinoAPI（`neutrino`）

- 请求：`POST https://neutrinoapi.net/bin-lookup`，请求头 `User-ID`、`API-Key`，表单字段 `bin-number`（可带 `customer-ip`，脚本留空）。
- 返回字段：`valid`、`bin-number`、`card-brand`、`card-type`（DEBIT/CREDIT/CHARGE CARD）、`card-category`、`country`、`country-code`、`country-code3`、`currency-code`、`issuer`、`issuer-website`、`issuer-phone`、`is-commercial`、`is-prepaid`、`is-reloadable`。
- 非 200 时响应体含 `api-error` 字段；密钥错误常见 HTTP 403。

### 2.6 API Ninjas（`api_ninjas`）

- 请求：`GET https://api.api-ninjas.com/v2/bin?bin={bin}`，请求头 `X-Api-Key`。
- 返回数组，取第一条：`bin`、`brand`、`type`、`categories[]`、`issuer`、`country_iso2`、`country`、`is_valid`、`is_eu`、`is_eea`、`is_sepa`。`brand/type/categories/issuer/is_valid` 在免费档可能缺省。
- `categories` 是标签数组（如 `debit`、`classic`、`prepaid`、`business`、`virtual`、`rewards`…），脚本把它拼成 `category`，并据此推断 `prepaid`（含 `prepaid`）与 `commercial`（含 `business/corporate/government/purchasing/fleet`）。
- 鉴权失败返回 HTTP 400/401，消息为 `Invalid API Key.`。

### 2.7 APIVerve（`apiverve`）

- 请求：`GET https://api.apiverve.com/v1/binlookup?bin={bin}`，请求头 `x-api-key`。
- 返回 `{"status":"ok","error":null,"data":{...}}`；`data` 含 `bin`、`brand`、`type`、`category`、`isPrepaid`、`isCommercial`、`isReloadable`、`level`、`country`、`issuer{name,country,phone,website,city}`、`location{alpha2,alpha3,currency,isEU,isEEA,isSEPA}`、`number{scheme,lengths,luhn,code}`。
- 免费档只返回 `brand/type/country/issuer.name/number`，`category`、`isPrepaid`、`isCommercial`、`level`、`location` 等为 `null`，脚本对 null 字段按“未提供”处理。
- 鉴权失败返回 HTTP 401，`message` 为 `Invalid API key...`。

### 2.8 Adyen BinLookup（`adyen`）

- 请求：`POST https://checkout-test.adyen.com/v71/binLookup/get3dsAvailability`（`ADYEN_ENV=live` 时换成 `checkout-live.adyen.com`），请求头 `x-API-Key`、`Content-Type: application/json`。
- 请求体：`{"cardNumber": "<BIN 前缀>", "merchantAccount": "<ADYEN_MERCHANT_ACCOUNT>"}`。脚本把用户给的 6–11 位前缀直接放进 `cardNumber`，不构造完整卡号；若 Adyen 返回格式/长度校验错误，原样显示其错误信息，改用其他源即可。
- 返回字段：`threeDS1Supported`、`threeDS2supported`（注意官方拼写为小写 s）、`threeDS2CardRangeDetails[]{brandCode,startRange,endRange,threeDS2Version,threeDSMethodURL}`、`dsPublicKeys[]{brand,directoryServerId,publicKey}`、`binDetails.issuerCountry`。
- 归一化：`scheme` 取 `dsPublicKeys[0].brand` 或卡段 `brandCode`，`country_code` 取 `binDetails.issuerCountry`，3DS 信息放入 `extra`，在摘要中单独展示为 `3DS1 支持 / 3DS2 支持`。

## 3. 归一化与共识规则

每个来源的结果统一为：

```text
scheme, brand, type, category, prepaid, reloadable, commercial,
issuer, country, country_code, currency, phone, website, extra
```

- `scheme`：`canon_scheme()` 把 visa / mastercard / amex / discover / jcb / unionpay / diners / maestro / rupay / elo / vpay / cirrus / private_label / ebt / uatp / local 等归并到统一键；`VISA/DANKORT` 归为 `visa` 并保留 `brand` 作为产品名。
- `type`：`debit`、`credit`、`charge`、`prepaid`、`atm`。
- `country`：优先用 ISO2；只有国名时用内置表 + `open_bins` 的 `CountryName→iso2` 映射补齐。展示时 HK/TW/MO 显示为“中国香港/中国台湾/中国澳门”。
- `issuer`：比较时去掉标点与 BANK/LTD/A/S 等通用词，取剩余词集合；完全相同、包含、或 Jaccard ≥ 0.6 视为同一家，否则记为冲突（例如 `DJURSLANDS BANK` 与 `VESTJYSK BANK A/S` 会正确判为不同）。
- `prepaid / commercial / reloadable`：只统计明确给出布尔值的来源；有分歧时标记冲突并取多数。
- 冲突时的优先顺序（数字越小越优先）：`binlist(10) → neutrino(15) → handyapi(30) → api_ninjas(40) → apiverve(45) → adyen(60) → local(70)`。
- 本地开放库仅作为反查与交叉参考；与实时源冲突时以实时源为准。

## 4. 缓存、配额与本地库

`~/.binlookup/binlookup.db` 中的表：

| 表 | 用途 |
| --- | --- |
| `open_bins` | 开放数据集（6 位卡段）及索引 |
| `cache(source, bin, fetched_at, payload)` | 查询缓存；只缓存 `ok` 与 `not_found`，默认 30 天（`--ttl` 调整） |
| `quota_log(source, ts)` | binlist.net 实际请求时间，用于本地 5 次/小时限流 |
| `source_state(source, blocked_until, note)` | 429 后的冷却截止时间（binlist 3600 秒，其他源 900 秒） |
| `meta(k, v)` | 数据集同步时间、行数、来源、许可 |

- 缓存键：binlist 用前 8 位，其余用完整输入前缀。
- `--refresh` 忽略缓存重新请求；`--no-cache` 不读不写缓存；`--no-network` 只用缓存与本地库。

## 5. 常见报错与排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `[限流] binlist.net 触发限流` | 超过 5 次/小时或共享 IP 被限 | 等约 1 小时；改用 handyapi/local；或配置商业 API |
| `[跳过] binlist.net 免费配额已用尽` | 本地配额记录已满 5 次 | 同上；不要用 `--refresh` 绕过 |
| `[跳过] 未配置密钥（需 …）` | 环境变量缺失 | 设置对应变量后重试，或忽略该源 |
| `[失败] … 401/403` | 密钥无效或无权限 | 检查密钥与账号开通状态 |
| `[跳过] 本地开放数据未同步` | 尚未 `sync` | 运行 `sync` 或 `sync --file <csv>` |
| `[无记录]`（全部来源） | 卡段确实未被收录，或为很新的 8 位卡段 | 用 8 位重查；稍后重试；人工查 binlist.io / FraudLabs Pro |
| `输入长度为 N 位，超出 BIN/IIN 前缀范围` | 输入了完整卡号 | 让用户只给前 6–8 位；不要回显原输入 |
| `sync` 下载失败 | 网络不通 | 手动下载 CSV 后 `sync --file` |

## 6. 合规提示

- 只提交 BIN 前缀，不提交完整卡号、有效期、CVV；脚本对 ≥12 位输入直接拒绝且错误信息不回显输入。
- 开放数据集遵循 CC-BY-4.0，输出中保留署名。
- BIN 元数据只能说明卡段属性，不能保证某商户/订阅一定扣款成功，也不能替代持卡人授权。
