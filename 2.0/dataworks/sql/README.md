# 标准化数仓加工逻辑

由 `python3 2.0/dataworks/standard/build.py` 生成，与字典页「表清单 → 加工逻辑」一致；每段都经 sqlglot（spark）解析，输出列与字典字段清单逐一核对。

| 层 | 脚本数 | 待确认字段 |
|---|---|---|
| ODS | 170 | 0 |
| DIM | 26 | 1 |
| DWD | 30 | 1 |
| DWS | 17 | 0 |
| ADS | 22 | 0 |

## 约定

- 调度参数：`bizdate` = 业务日期（yyyyMMdd，DataWorks `$[yyyymmdd-1]`）；分区统一 `travel_date`。
- ODS：`ods/*.json` 为数据集成脚本模式配置。增量表按 `update_time`（无则创建时间）取当天变更；只同步字典里的列；分表多表读取；历史库只在初始化时补一次。
- 脱敏在读端完成，明文不落数仓：
  - 手机号 = 前 7 位号段 + `#` + SHA256；
  - 证件号（18 位）= 地区 6 位 + 出生年 4 位 + 性别位 + `#` + SHA256；
  - DWD 用 `SUBSTRING_INDEX(x, '#', -1)` 取哈希、`SUBSTRING_INDEX(x, '#', 1)` 取前缀（归属地 / 性别 / 年龄）。
- Spark 参数：订单明细按下单日动态分区覆盖，需 `spark.sql.sources.partitionOverwriteMode=dynamic`；明细关联订单时带下单日分区条件，依赖动态分区裁剪（Spark 3 默认开启）。
- 去重类指标存位图：`TO_BITMAP / BITMAP_UNION / BITMAP_COUNT` 与 PFT3.0 同一套 UDF。
- 累计维表、订单明细先写 `tmp` 临时表再覆盖（Spark 不允许同表边读边覆盖），需要 `tmp` 库。
- 「待确认」：源字段未同步或码值需业务确认；「过渡期从旧表平移」：旧宽表逻辑分散在多张中间表，先平移保证下游切换，再逐字段改为从 ODS 计算。

## 分层原则

- **DWD 明细**：粒度取最细；同一业务过程、同一粒度的表合成一张宽表（类型列区分来源），粒度不同或列重合很少的保持独立，不强合：
  - `dwd_ord_order_action_di` = 订单操作 + 核销（同一张轨迹表、一次操作一行；核销 = `track_action = 'VERIFY'`，核销指标再加 `verify_ticket_qty > 0`）；
  - `dwd_ord_card_trade_di` = 年卡 + 园区一卡通交易（`card_kind`）；`dwd_opr_product_open_di` = 模块 + 套餐开通（`open_kind`）。
  - 合并表汇总时必须带类型过滤，DWS 生成器已按来源统一加上。
- **DWS 汇总**：指标在 DWS 按粒度阶梯统计，越往上越由下层上卷、不重复扫明细：
  - 交易：`dws_ord_supplier_order_di`（供应商×订单×日，唯一扫交易明细的一张）→ `dws_ord_supplier_ticket_di`（供应商×票×日 + 渠道 / 支付方式 / 分销商 / 主子单 / 团散 / 客源省）→ `dws_ord_supplier_di`（供应商×日）；
  - 分时：`dws_ord_supplier_ticket_hrs`；画像、提前预订、套票子票、年卡、出入园、零售等专题汇总都带 供应商 维度；
  - 订单数在订单级是 0 / 1，上卷时求和即去重数（一张订单只落一个分组）；位图指标上卷用 `BITMAP_UNION`，时点值用 `MAX`。
- **ADS / 应用库**：只取 DWS 结果按应用需要轻聚合或转置；超出标准粒度的扩展（项目报表、客户专项、行转列）在 ADS 加工或导出到应用库加工。

## 性能约定

- 每张来源表在一个子查询里预聚合（一次扫描），多来源 `UNION ALL` 后按粒度汇总，不做明细级 JOIN。
- 扩展报文（JSON）一次解析：`LATERAL VIEW JSON_TUPLE` 一次取多个键，不对同一列多次 `GET_JSON_OBJECT`（订单操作、应用开通已改）。
- 「第几单」类序号：历史单数（本表历史分区计数）+ 当日序号，不每天对全量历史开窗排序（资源中心订单已改；该表调度依赖自身上一日分区）。
- 小维表、码表一律 `/*+ BROADCAST */`；明细关联订单带下单日分区条件，走动态分区裁剪。
- 同一张大表在一段 SQL 里只扫一次（如西安博物院日报：游客轨迹按月扫一次，当日 / 本月指标共用）。

## UDF

| UDF | 用途 | 为什么不用内置函数 |
|---|---|---|
| `TO_BITMAP` / `BITMAP_UNION` / `BITMAP_COUNT` | 去重人数（购买人、登录商户、UV）按任意周期合并 | Spark 无原生位图；与 PFT3.0 同一套 RoaringBitmap UDF / UDAF |
| `XXHASH64`（内置） | 把证件 / 手机哈希转成 64 位整数进位图 | 内置即可，不另写 |
| `udf_idcard_info(idcard_masked, ref_date)` → struct(region6, gender, age) | 游客明细、取票人：证件前缀解析地区 / 性别 / 年龄 | 现为字符串截取 + CASE，多处重复；做成 UDF 后口径一处维护（可选，性能差别不大） |
| `udf_identity_flags(identity_items)` → map | 景旅认证 17 + 13 类身份标志 | 现为 30 个 `LIKE` 逐项匹配；数据量小，暂不需要，认证类别再增加时改 UDF |

其余加工（JSON、窗口、地区 / 号段关联）用内置函数即可满足性能，不引入 UDF。

## 上线顺序

ODS（同步）→ `dim_opr_dict_f`、地区 / 号段 / 证件地区码表 → `dim_sup_member_df` → `dim_prd_scenic_df` → `dim_prd_ticket_df` → `dim_prd_product_df`
→ `dwd_ord_order_di` → 订单操作（含核销）/ 游客 / 分销 → `dim_sup_member_relation_zip` → `dim_sup_supplier_df`、`dim_cus_tourist_df` → `dim_cus_user_df`
→ DWS（订单级 → 票级 → 供应商级）→ ADS。

每张表上线后与它替代的旧任务并行跑 7 天、按日对数（脚本头部列出了替代的旧任务），一致后下线旧任务。

## 其他

- `report/industry_report.sql`：行业报告取数（手写，不由 build 生成），方案见 `dataworks/docs/行业报告取数方案.md`。
