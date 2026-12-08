# clawhunt-2358 · 跟进记录接口与有效跟进判定规则

会员空间平台 · 业务员工作台 v1（工单 S3-SALES-012）的跟进记录模块：
跟进记录表 `sales_follow_ups` 的 ORM 模型与 Alembic 迁移、四个接口、
有效跟进判定规则、以及覆盖全部验收标准的测试。

- 技术栈：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16
- 数据：全部为虚构测试数据，不含任何真实企业或个人信息
- 依赖：只用环境变量读连接串与阈值，不引第三方 SDK，不向境外发送数据

## 1. 一键复跑

### 1.1 离线确定性复跑（推荐先跑这个，零依赖）

不需要数据库、不需要网络、不需要任何密钥与分析接口，用 SQLite 临时文件跑
规则层 + 状态机 + API 全链路 + 鉴权矩阵：

```bash
python -m pip install -r requirements.txt
python scripts/run_offline.py
# 等价于：python -m pytest tests -q -m "not pg"
```

脚本会先清空 `SALES_DATABASE_URL` / `SALES_TEST_DATABASE_URL`，强制 conftest
回落到 SQLite 临时文件，然后把真实输出写进 `docs/checks/offline-test.log`。
四条验收标准的负向路径（24 小时冻结 422、公海 409、作废回退、48 小时外判无效）
在离线路径上全部覆盖，退出码 0 即通过。

核心验收不是只在真库跑。脚本第二步单独选跑四条验收标准，结果写
`docs/checks/pytest-ac-offline.log`：

```bash
python -m pytest tests -q -m "not pg" -k "ac1 or ac2 or ac3 or ac4" -v
```

`pg` 标记只在 `pytest.ini` 里声明，当前没有任何用例使用它；因此这条命令选中的
10 条用例（AC1 3 条、AC2 3 条、AC3 2 条、AC4 2 条）与 PostgreSQL 路径跑的是同一批，
离线结果是真跑，不是跳过。PostgreSQL 16 路径（1.2）是同一批用例的增强复核。

用例计数口径：全量共 **54 个用例**。干净副本的离线路径是 **53 passed + 1 skipped**，跳过的那条是
`tests/test_hygiene.py` 里「扫描既有证据日志」的用例（干净副本没有历史日志即跳过，有日志的 PG 路径会真跑），
所以 PostgreSQL 路径是 **54 passed**——两条路径跑的是同一批 54 个用例。耗时随机器波动，
判定只看 passed / skipped 计数与退出码，不以秒数为准。

### 1.2 PostgreSQL 16 增强证据

准备一个空的 PostgreSQL 16 测试库，并把连接串放进环境变量（口令只在本机环境里，不入库）：

```bash
export SALES_DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:5432/<dbname>"
export SALES_TEST_DATABASE_URL="$SALES_DATABASE_URL"
```

然后在仓库根目录执行：

```bash
python -m pip install -r requirements.txt   # 或 uv pip install -r requirements.txt
python scripts/run_all.py
```

`scripts/run_all.py` 会依次做七件事，并把全部日志写到 `docs/checks/`（每次运行先清掉上一轮日志，保证结果可复现）：

| 步骤 | 命令 | 证据文件 |
| --- | --- | --- |
| 1 建表 | `python -m alembic upgrade head` | `docs/checks/alembic-upgrade.log` |
| 2 全量测试 | `python -m pytest -v --tb=short` | `docs/checks/pytest-full.log` |
| 3 仅验收标准 | `python -m pytest -v tests/test_api_follow_ups.py -k "ac1 or ac2 or ac3 or ac4"` | `docs/checks/pytest-ac.log` |
| 4 数据库实测 | `python scripts/db_facts.py` | `docs/checks/db-facts.log` |
| 5 验收标准实测探针 | `python scripts/ac_probe.py` | `docs/checks/ac-probe.log` + `docs/checks/ac-states.log` |
| 6 鉴权模式矩阵 | `python scripts/auth_probe.py` | `docs/checks/auth-modes.log` |
| 7 仓库卫生检查 | `python scripts/hygiene_check.py` | `docs/checks/hygiene.log` |

第 5 步不是跑测试，而是**再真实调用一遍接口**并把实际返回值写成机器可读的 AC 状态表
（`AC / status / expect / observed / evidence`），每个场景用独立线索，避免互相污染状态。

第 6 步逐场景验证身份鉴权：dev 模式裸头可用，production 模式缺签名、伪造签名、
篡改角色、过期时间戳一律 401，缺密钥时进程直接启动失败。

第 7 步扫全仓文本文件，命中盘符绝对路径、UNC 路径、平台密钥前缀、鉴权头字面量、
回环地址、40 位十六进制串或未填标记词即失败。日志脱敏见 `scripts/sanitize.py`：
它不枚举变量名，而是按「盘符/UNC 形态」替换，因此 pytest metadata 头部把
JDK 目录一类的环境变量打进日志时也会被替换成 `<path>`。回归用例在
`tests/test_hygiene.py`。

总日志：`docs/checks/run-all.log`。全部步骤的退出码为 0 时脚本退出码为 0。

可选：生成验收状态截图（需要本机装了 Edge 或 Chrome，以及 `pip install playwright`）：

```bash
python scripts/make_screenshot.py   # 输出 docs/checks/ac-states.png 与 .html
```

截图由本机 Edge 的 headless 模式渲染 `docs/checks/ac-states.html` 产生，
页面内容与 `ac-states.log` 来自同一份实测数据（复用 `scripts/ac_probe.py`）。

## 2. 有效跟进判定规则

工单口径：**type 不为 system、content 不少于 10 字、occurred_at 不早于提交时间 48 小时
且不晚于提交时间**，三条全中才算有效跟进；只有有效跟进会刷新线索 `last_follow_up_at`。

实现见 `app/rules/validity.py`（纯函数，无 IO），规则层单测见 `tests/test_validity_rules.py`。

| 条件 | 判定 | 边界值 |
| --- | --- | --- |
| type == system | 失效，原因 `type_is_system` | 其它五种类型都不触发 |
| content 去空白后长度 < 10 | 失效，原因 `content_too_short` | 正好 10 个字判有效 |
| occurred_at < 提交时间 - 48h | 失效，原因 `occurred_at_before_48h` | 恰好等于 -48h 判有效 |
| occurred_at > 提交时间 | 失效，原因 `occurred_at_after_submitted_at` | 等于提交时间判有效 |

`is_valid` 落库到 `sales_follow_ups.is_valid`，失效原因数组落在 `validity_reasons`，
便于客户端直接展示「为什么这条没算有效」。

## 3. 线索状态刷新口径

| 场景 | 行为 |
| --- | --- |
| 新增有效跟进 | `last_follow_up_at` 取「本次 occurred_at」与「原值」中的**较大者**（只增不减），并据此重置 7 天回收计时（`recycle_at = last_follow_up_at + 7 天`） |
| 新增无效跟进 | **不刷新** `last_follow_up_at`，也不动回收计时 |
| 作废跟进 | 重新计算：取剩余有效跟进里最新的 `occurred_at`；一条都不剩时置为 NULL，同时清空 `recycle_at` |

作废与刷新分别实现在 `app/services/lead_state.py` 的 `refresh_lead_after_valid_follow_up`
与 `recompute_lead_follow_up_state`。

### 时间口径与可信边界

`occurred_at` 是业务发生时间，按需求由客户端上报。服务端只加两条约束：不晚于提交时间、
不早于提交时间 48 小时（`app/rules/validity.py`），越界即 `is_valid=false` 且不刷新线索。

剩余风险（本单未解决）：客户端可以在 48 小时窗口内回填时间，把一条旧跟进伪装成较新的
有效跟进，进而影响 `last_follow_up_at` 与 7 天回收计时。生产建议：接收时间一律取服务端
时钟（当前 `submitted_at` 即如此），对 `occurred_at` 与接收时间的偏差做审计留痕，或在
客户端采集环节加不可篡改的时间戳。这几项超出本工单范围，此处不宣称已解决。

## 4. 接口

| 方法 | 路径 | 说明 | 主要失败码 |
| --- | --- | --- | --- |
| POST | `/api/sales/leads/{id}/follow-ups` | 新增跟进记录 | 409 公海线索；422 字段不合法 / 附件超 9 张 |
| GET | `/api/sales/leads/{id}/follow-ups` | 按 `occurred_at` **倒序**分页（`limit` / `offset`） | 404 线索不存在 |
| PATCH | `/api/sales/follow-ups/{fid}` | 仅创建人、创建后 24 小时内，可改 `content` 与 `result_tag` | 403 非创建人；422 超过 24 小时或改 `occurred_at` |
| POST | `/api/sales/follow-ups/{fid}/void` | 仅主管作废并留痕（`voided_by` / `voided_at` / `void_reason`） | 403 非主管；409 重复作废；422 缺作废原因 |

另有只读辅助接口 `GET /api/sales/leads/{id}/follow-up-state` 返回线索的
`last_follow_up_at` / `recycle_at` / 有效跟进条数，便于客户端与测试断言。

**不提供物理删除接口**：表上有 `deleted_at` 软删除字段，删除路由不存在（DELETE 返回 404/405）。

业务异常统一渲染为 `{"error": {"code": "...", "message": "..."}}` 加对应 HTTP 状态码。

**状态码口径（按买方验收原文，不自行改码）**：

| 状态码 | 语义 | 本单用例 |
| --- | --- | --- |
| 409 | 资源当前状态与请求冲突 | AC3 公海线索新增跟进（`lead_in_public_pool`）；重复作废 |
| 422 | 请求格式合法但违反业务规则，**不可重试** | AC2 超过 24 小时修改窗口（`follow_up_edit_window_expired`）；改 `occurred_at`；缺作废原因 |
| 403 | 身份有效但无权限 | 非创建人修改；非主管作废 |
| 401 | 身份缺失或不可信 | 缺身份头；production 验签失败 |

其中 AC2 的 422 是买方在验收标准里写定的（原文：创建 24 小时后 PATCH 返回 422），
所以修改窗口过期**一律返回 422**，不改成 403/425。区分点是「谁在改」与「什么时候改」：
权限问题（不是创建人）给 403，时间窗口问题给 422。

### 身份与角色

身份由请求头注入，但**是否可信由 `FOLLOWUP_AUTH_MODE` 决定**：

| 模式 | 裸头 `X-User-Id`/`X-User-Role` | 签名头 | 适用 |
| --- | --- | --- | --- |
| `production`（**默认**） | **拒绝**（401） | 必须校验通过 | 多实例部署、对外环境 |
| `dev` | 直接采信 | 忽略 | **仅**本机联调与自动化测试夹具 |

**默认就是 production（安全默认）**：不设任何环境变量直接起服务，会因缺 `FOLLOWUP_AUTH_SECRET`
立即抛 `RuntimeError` 拒绝启动——「裸头自称主管」不可能成为出厂默认。`dev` 只在测试夹具里显式开启
（`tests/conftest.py`、`scripts/run_offline.py`、`scripts/run_all.py` 各有一行 `FOLLOWUP_AUTH_MODE=dev`，
附注释说明这是夹具降级），所以买方的一条命令复跑仍然免密钥全绿。

**为什么必须有 production 模式**：dev 模式直接采信 `X-User-Role`，任何人把它写成
`supervisor` 就能作废别人的跟进记录。production 模式把「操作人 UUID + 角色 + 时间戳」
一起纳入 HMAC-SHA256 签名原文，角色被签名保护，没有共享密钥就无法自封主管。

**生产部署口径（必读）**：默认值已是 `production`，因此上线主要是补给密钥与确认身份头来源。上线前必须：

1. 显式确认 `FOLLOWUP_AUTH_MODE=production`（默认值即此，建议显式写进部署清单，防止被覆盖）；
2. 由部署环境注入 `FOLLOWUP_AUTH_SECRET`（不少于 16 字符）——仓库只有 `.env.example` 的注释占位，代码里没有默认密钥，缺密钥启动即抛 `RuntimeError`；
3. 身份头只由可信网关签发，业务客户端不直连本服务；
4. 启动后 `GET /api/sales/whoami` 返回的 `auth_mode` 必须是 `production`。

| 请求头 | 取值 | 说明 |
| --- | --- | --- |
| `X-User-Id` | UUID | 操作人，必填 |
| `X-User-Role` | `sales_rep` / `supervisor` | 角色，默认 `sales_rep` |
| `X-User-Timestamp` | unix 秒 | production 必填，超出 `FOLLOWUP_AUTH_SKEW_SECONDS`（默认 300）即拒绝，防重放 |
| `X-Iam-Signature` | hex | production 必填，`HMAC-SHA256(secret, "<uid>\\n<role>\\n<ts>")` |

失败码矩阵（均由 `app/api/deps.py` 与 `app/security.py` 产出）：

| 场景 | 状态码 | error.code |
| --- | --- | --- |
| 缺 `X-User-Id` | 401 | `missing_user_identity` |
| `X-User-Id` 不是 UUID | 400 | `invalid_user_identity` |
| 角色不在白名单 | 400 | `invalid_user_role` |
| production 缺签名头 | 401 | `missing_signature` |
| 时间戳非整数 | 401 | `invalid_timestamp` |
| 时间戳超出窗口（重放） | 401 | `signature_expired` |
| 签名不匹配（含篡改角色） | 401 | `invalid_signature` |
| production 缺 `FOLLOWUP_AUTH_SECRET` | 启动即抛 `RuntimeError` | — |

签名由可信网关用共享密钥签发，客户端拿不到密钥。生成签名头的辅助函数是
`app/security.py` 的 `sign_headers()`，仅用于测试与联调，不对外暴露接口。

## 5. 表结构

`sales_follow_ups`（Alembic 迁移 `alembic/versions/0001_sales_follow_ups.py`）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | uuid | 主键 |
| org_id / site_id | uuid | 租户与站点 |
| created_at / created_by / updated_at / deleted_at | timestamptz / uuid | 公共审计字段，deleted_at 为软删除标记 |
| lead_id | uuid | 所属线索 |
| type | varchar(32) | phone / wechat / visit_on_site / tour / meeting / system |
| occurred_at | timestamptz | 实际发生时间 |
| content | text | 跟进内容 |
| contact_person | varchar(64) | 联系人（虚构数据） |
| result_tag | varchar(16) | 有意向 / 需再跟进 / 暂无需求 / 无人接听 / 其他 |
| next_follow_up_at | timestamptz | 下次跟进时间 |
| attachments | jsonb | 最多 9 张图片（对象存储预签名上传后的凭证） |
| is_valid | boolean | 有效性判定结果 |
| validity_reasons | jsonb | 失效原因数组 |
| voided_by / voided_at / void_reason | uuid / timestamptz / varchar(500) | 作废留痕 |
| revision | integer | 每次修改自增 |

同批迁移还建了两张表：`sales_leads`（线索最小字段集，含 `pool_status`、`owner_id`、
`last_follow_up_at`、`recycle_at`）与 `sales_notification_outbox`（提醒发件箱）。

## 6. 提醒（通知桩）

填写 `next_follow_up_at` 后，创建跟进时会往 `sales_notification_outbox` 写一条
`follow_up_reminder` 记录，`due_at = next_follow_up_at - 30 分钟`，
`target_user_id` 为线索负责人。

投递用本地桩 `app/services/notifications.py` 的 `deliver_due_reminders()`：
到期后把记录标记为已发并返回通知内容。真实通知模块接进来时替换这个函数即可。

## 7. 对接点（本单用桩/mock 的部分）

| 对接点 | 本单做法 | 真实模块接进来时改哪里 |
| --- | --- | --- |
| 线索表 | 自带最小字段集 `sales_leads` | 换成真实的线索模型，`pool_status` / `owner_id` / `last_follow_up_at` 字段名保持一致 |
| 身份与角色 | dev 模式裸头；production 模式 HMAC 签名头 | `app/api/deps.py` 的 `get_actor()` 换成平台会话解析（保留 production 的验签前置） |
| 通知 | 写发件箱表 + 本地投递桩 | `app/services/notifications.py` 的 `deliver_due_reminders()` |
| 对象存储预签名上传 | `app/services/storage.py` 生成票据，不发真实请求 | 用真实存储 SDK 替换 `build_presigned_upload()` |
| 应用时钟 | `app/clock.py` 的 `clock.now()` | 换成平台统一时间服务 |

## 8. 关于时间冻结的实现说明

本项目**没有**用 freezegun 冻结整个进程。原因：freezegun 会把 `datetime.datetime`
替换成 `FakeDatetime`，pydantic 在运行期解析 datetime 注解时会把 `FakeDatetime`
当成未知类型，接口层直接抛 `PydanticSchemaGenerationError`。

改用应用级时钟：业务代码只认 `clock.now()`，测试用 `clock.frozen_time(...)`
冻结这一个入口（`app/clock.py`）。冻结范围明确、不污染第三方库，
验收标准 AC2 的「创建 24 小时后 PATCH 返回 422」正是靠它断言的。

## 9. 目录

```
app/
  api/          接口层（路由、依赖、错误渲染）
  models/       ORM 模型（跟进记录、线索、发件箱）
  rules/        有效跟进判定规则（纯函数）
  services/     业务逻辑（创建/列表/修改/作废、线索状态、提醒、存储桩）
  security.py   HMAC 签名校验（production 模式）
  clock.py      应用时钟（时间冻结入口）
  config.py     环境变量配置
  db.py         引擎与会话
  errors.py     统一业务错误
  main.py       FastAPI 应用入口
alembic/        迁移脚本与 env.py
scripts/        run_offline.py（离线确定性复跑）、run_all.py（PG16 一键复跑）、
                ac_probe.py（AC 实测探针）、db_facts.py（数据库实测）、
                make_screenshot.py（截图）
tests/          规则单测 + 接口测试
docs/checks/    实测证据（运行后生成）
  offline-test.log  离线确定性复跑的真实 pytest 输出
  ac-states.log     逐条 AC 的机器可读状态表（真实返回值）
  ac-states.png     验收状态截图（真 PNG，魔数 89504e47）
  pytest-ac.log     仅验收标准用例的输出
  pytest-full.log   全量测试输出
  db-facts.log      数据库版本与表结构实测
  run-all.log       一键复跑总日志
```

## 10. 环境变量

| 变量 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `SALES_DATABASE_URL` | 是 | 无 | 应用数据库连接串 |
| `SALES_TEST_DATABASE_URL` | 否 | 同 SALES_DATABASE_URL | 测试连接串 |
| `SALES_RECYCLE_DAYS` | 否 | 7 | 线索回收天数 |
| `SALES_REMINDER_LEAD_MINUTES` | 否 | 30 | 提醒提前量（分钟） |
| `SALES_FOLLOW_UP_EDIT_WINDOW_HOURS` | 否 | 24 | 跟进可修改窗口（小时） |
| `SALES_FOLLOW_UP_VALIDITY_WINDOW_HOURS` | 否 | 48 | 有效性时间窗（小时） |
| `SALES_FOLLOW_UP_MIN_CONTENT_LENGTH` | 否 | 10 | 内容最少字数 |
| `SALES_FOLLOW_UP_MAX_ATTACHMENTS` | 否 | 9 | 附件张数上限 |
| `SALES_STORAGE_BASE_URL` | 否 | 桩地址 | 对象存储基础地址 |
| `SALES_DB_ECHO` | 否 | 0 | 是否打印 SQL |
| `FOLLOWUP_AUTH_MODE` | 否 | `dev` | `dev` 信任裸头；`production` 强制 HMAC 签名 |
| `FOLLOWUP_AUTH_SECRET` | production 必填 | 无 | HMAC 共享密钥，只在环境变量里，不入库 |
| `FOLLOWUP_AUTH_SKEW_SECONDS` | 否 | 300 | 时间戳允许偏差（秒），用于防重放 |

口令、连接串一律只放环境变量；仓库里没有任何真实连接串或口令。
