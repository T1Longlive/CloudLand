# Cloudland Postman 接口测试

按企业常见做法组织：**Workspace → Environment → Collection（按业务域分文件夹）→ Request（断言 / 变量提取）→ Newman 自动化 / CI**。

## 1. Postman 资产

| 类型 | 名称 | ID |
| --- | --- | --- |
| Workspace | Cloudland API - Enterprise QA | `3f4bfa8a-921e-46f7-b825-fa9443704484` |
| Collection | Cloudland API - Enterprise Test Suite | `08b6894d-0653-45b7-a1f0-3a91c1658a98` |
| Environment | Cloudland - Local (Full Suite) | `317ae0f1-5114-4b5c-83b2-ad6f271127db` |
| Environment | Cloudland - Local Docker | `ae80b47d-6c37-4107-9bec-f8362c379f10` |
| Environment | Cloudland - Production (Read-only Smoke) | `7de858e1-74e6-41fb-a6c9-05b24266fd0e` |

本目录同时保留可离线运行的导出文件：

- [Cloudland.postman_collection.json](./Cloudland.postman_collection.json)
- [Cloudland.local.postman_environment.json](./Cloudland.local.postman_environment.json)
- [Cloudland.production.postman_environment.json](./Cloudland.production.postman_environment.json)
- [reports/prod-smoke.json](./reports/prod-smoke.json)
- [reports/prod-smoke.html](./reports/prod-smoke.html)（可视化冒烟报告）

## 2. 集合结构（按风险与业务域分层）

```
00 - Public Smoke & Contract       公开只读：健康检查、土地/产品列表与详情
01 - Auth & Session                登录、token 静默续期、错误密码/不存在账号
02 - Authorization & Security      401/402/403、客户 vs 管理员权限矩阵
03 - Land (Write - Local only)     土地新增/删除（multipart）
04 - Product (Write - Local only)  产品新增/删除（multipart）
05 - Order                         我的订单、后台分页、下单、Excel 导出
06 - Trolley                       购物车查询/加购
07 - Alipay                        支付下单、同步回跳、异步回调契约
08 - Message & Subscription        留言、订阅、后台分页、推送
09 - Security Contract (no auth)   无 token 必须 401
```

命名前缀即执行顺序；写操作统一放 `Write - Local only`，避免误跑生产。

## 3. 企业化约定

- **环境隔离**：`baseUrl`、账号、`landId/productId` 全部走环境变量，不在请求里写死主机。
- **认证方式**：后端使用自定义请求头 `token`（不是 Bearer），集合级 Auth 配置为 API Key → Header `token` → `{{token}}`。
- **token 生命周期**：登录成功后从 `Result.msg` 提取 JWT 写入集合变量，后续请求自动携带；`POST /user/login` 的静默登录请求验证续期。
- **双层断言**：既断言 HTTP 状态码，也断言业务码（如 `20005`、`10004`、`20001`），避免“业务失败仍返回 HTTP 200”。
- **负向用例**：错误密码、不存在账号、无 token、非法 token、客户访问后台接口。
- **契约断言**：土地/产品字段必须包含 `id/landName/price/area/status` 等关键字段。
- **统一响应时间门禁**：集合级测试脚本要求 `< 3000ms`。
- **生产只读**：生产环境只运行 `00` 与 `09` 文件夹；具备写/发邮件能力的文件夹只在本地专用环境运行。

## 4. 本地运行

前置：后端 `http://localhost:9090/api`、MySQL、Redis 在线，并导入
[seed_test_accounts.sql](../../testing/api/data/seed/seed_test_accounts.sql)：

```bash
mysql -h127.0.0.1 -uroot -p cloudland < testing/api/data/seed/seed_test_accounts.sql
```

Postman 客户端：导入 collection 与 `Cloudland.local.postman_environment.json`，选择 Local 环境后按文件夹运行。

Newman（命令行 / CI）：

```bash
npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.local.postman_environment.json \
  --folder "00 - Public Smoke & Contract" \
  --folder "01 - Auth & Session" \
  --folder "02 - Authorization & Security" \
  --timeout-request 15000
```

写操作（会改库，仅本地）：

```bash
npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.local.postman_environment.json \
  --folder "03 - Land (Write - Local only)" \
  --folder "04 - Product (Write - Local only)" \
  --folder "05 - Order" \
  --folder "06 - Trolley"
```

> `03/04` 的新增请求是 `multipart/form-data`，需要在 Postman 里选择本地文件；`08` 的推送会真实发送订阅邮件。

## 5. 生产只读冒烟

```bash
npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.production.postman_environment.json \
  --folder "00 - Public Smoke & Contract" \
  --folder "09 - Security Contract (no auth)" \
  --reporters cli,json \
  --reporter-json-export postman/reports/prod-smoke.json
```

本次执行结果（2026-12-02）：

| 指标 | 结果 |
| --- | --- |
| 请求数 | 7 |
| 失败请求 | 0 |
| 断言数 | 29 |
| 失败断言 | 0 |
| 平均响应 | 158ms |
| 最慢请求 | `GET /actuator/health` 591ms |

## 6. 接入 CI

```yaml
- name: Postman smoke (read-only)
  run: |
    npx newman@6 run postman/Cloudland.postman_collection.json \
      -e postman/Cloudland.production.postman_environment.json \
      --folder "00 - Public Smoke & Contract" \
      --folder "09 - Security Contract (no auth)" \
      --reporters cli,json \
      --reporter-json-export postman/reports/prod-smoke.json
```

建议将生产凭据放入 Postman Vault 或 CI Secrets，不写入仓库；本地/测试环境使用 seed 账号即可。

## 7. 与仓库内其他测试的关系

- Postman 集合：面向“接口调试 + 手工/定时冒烟”，与 Postman 客户端、Newman 无缝协作。
- `testing/api`（pytest）：面向完整回归、并发、支付回调验签，适合 CI 全量。
- `testing/e2e`（Playwright）：面向真实浏览器交互。

三者互补：Postman 负责可读、可共享、可手工回放的接口资产；pytest 负责自动化的深度回归。
