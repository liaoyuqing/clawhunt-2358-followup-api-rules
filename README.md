# clawhunt-2358 · 跟进记录接口与有效跟进判定规则

会员空间平台 · 业务员工作台 v1（工单 S3-SALES-012）的跟进记录模块：
跟进记录表 `sales_follow_ups` 的 ORM 模型与 Alembic 迁移、四个接口、
有效跟进判定规则、以及覆盖全部验收标准的测试。

- 技术栈：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16
- 数据：全部为虚构测试数据，不含任何真实企业或个人信息
- 依赖：只用环境变量读连接串与阈值，不引第三方 SDK，不向境外发送数据

## 1. 一键复跑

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

`scripts/run_all.py` 会依次做五件事，并把全部日志写到 `docs/checks/`：

| 步骤 | 命令 | 证据文件 |
| --- | --- | --- |
| 1 建表 | `python -m alembic upgrade head` | `docs/checks/alembic-upgrade.log` |
| 2 全量测试 | `python -m pytest -v --tb=short` | `docs/checks/pytest-full.log` |
| 3 仅验收标准 | `python -m pytest -v tests/test_api_follow_ups.py -k "ac1 or ac2 or ac3 or ac4"` | `docs/checks/pytest-ac.log` |
| 4 数据库实测 | `python scripts/db_facts.py` | `docs/checks/db-facts.log` |
| 5 验收标准实测探针 | `python scripts/ac_probe.py` | `docs/checks/ac-probe.log` + `docs/checks/ac-states.log` |

第 5 步不是跑测试，而是**再真实调用一遍接口**并把实际返回值写成机器可读的 AC 状态表
（`AC / status / expect / observed / evidence`），每个场景用独立线索，避免互相污染状态。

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

### 身份与角色

请求头注入身份（本单的可替换最小实现）：

| 请求头 | 取值 | 说明 |
| --- | --- | --- |
| `X-User-Id` | UUID | 操作人，必填，缺失返回 401 |
| `X-User-Role` | `sales_rep` / `supervisor` | 角色，默认 `sales_rep` |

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
| 身份与角色 | 请求头 `X-User-Id` / `X-User-Role` | `app/api/deps.py` 的 `get_actor()` 换成平台会话解析 |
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
  clock.py      应用时钟（时间冻结入口）
  config.py     环境变量配置
  db.py         引擎与会话
  errors.py     统一业务错误
  main.py       FastAPI 应用入口
alembic/        迁移脚本与 env.py
scripts/        run_all.py（一键复跑）、ac_probe.py（AC 实测探针）、
                db_facts.py（数据库实测）、make_screenshot.py（截图）
tests/          规则单测 + 接口测试
docs/checks/    实测证据（运行后生成）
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

口令、连接串一律只放环境变量；仓库里没有任何真实连接串或口令。
