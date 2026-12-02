# Cloudland Postman 接口测试

Postman 资产已创建在账号 `t1longlive` 的 **Cloudland API - Enterprise QA** 工作区：

| 类型 | 名称 | ID |
| --- | --- | --- |
| Collection | Cloudland API - Enterprise Test Suite | `08b6894d-0653-45b7-a1f0-3a91c1658a98` |
| Environment | Cloudland - Local (Full Suite) | `317ae0f1-5114-4b5c-83b2-ad6f271127db` |
| Environment | Cloudland - Local Docker | `ae80b47d-6c37-4107-9bec-f8362c379f10` |
| Environment | Cloudland - Production (Read-only Smoke) | `7de858e1-74e6-41fb-a6c9-05b24266fd0e` |

本地可离线文件：

- [Cloudland.postman_collection.json](./Cloudland.postman_collection.json)
- [Cloudland.local.postman_environment.json](./Cloudland.local.postman_environment.json)
- [Cloudland.production.postman_environment.json](./Cloudland.production.postman_environment.json)
- [reports/prod-smoke.json](./reports/prod-smoke.json)
- [reports/prod-smoke.html](./reports/prod-smoke.html)

## 1. 集合结构

```
00 - Public Smoke & Contract       健康检查、土地/产品公开列表与详情
01 - Auth & Session                登录、token 续期、错误密码、不存在账号
02 - Authorization & Security      401/403、客户/管理员权限矩阵
03 - Land (Write - Local only)     土地新增/删除（multipart）
04 - Product (Write - Local only)  产品新增/删除（multipart）
05 - Order                         我的订单、后台分页、下单、Excel 导出
06 - Trolley                       购物车
07 - Alipay                        支付下单、回跳、回调契约
08 - Message & Subscription        留言、订阅、分页、推送
09 - Security Contract             无 token 必须 401
```

## 2. 企业化约定

- **环境隔离**：`baseUrl`、账号、`landId/productId` 走环境变量。
- **认证**：后端是自定义 `token` 请求头，集合级 Auth 配置为 API Key → Header `token` → `{{token}}`。
- **token 续期**：登录后从 `Result.msg` 提取 JWT 写入变量，静默登录请求验证续期。
- **双层断言**：同时断言 HTTP 状态码与业务码（`20005`、`10004`、`20002` 等）。
- **负向与鉴权矩阵**：错误密码、不存在账号、无 token、非法 token、客户访问后台。
- **写操作隔离**：`Write - Local only`，生产只跑 `00` 与 `09`。
- **配置门禁**：集合级 prerequest 强制 `baseUrl` 以 `/api` 结尾。
- **安全解析 JSON**：所有响应断言先 `try/catch` 解析，HTML 错误页会得到明确断言失败，而不是 `JSONError: Unexpected token '<'`。

## 3. JSONError 修复说明

若 `baseUrl` 写成 `http://43.136.135.75`（少了 `/api`），请求会命中前端 nginx：

- `POST /land/page` → `405 Not Allowed` HTML
- `GET /land/213` → 前端 `index.html`

旧脚本直接 `pm.response.json()` 会抛出 `JSONError: Unexpected token '<' at 1:1 <html>`。现在：

1. 集合级 prerequest 先校验 `baseUrl`，配置错误时直接给出 `baseUrl 配置错误：必须以 /api 结尾...`。
2. 每个 JSON 请求用 `try/catch` 解析，非 JSON 时输出：
   `返回了非 JSON 内容。常见原因：baseUrl 少了 /api（nginx 回退 index.html）或网关返回 HTML 错误页。前 200 字符：...`

## 4. 运行命令

生产只读：

```bash
npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.production.postman_environment.json \
  --folder "00 - Public Smoke & Contract" \
  --folder "09 - Security Contract (no auth)" \
  --reporters cli,json \
  --reporter-json-export postman/reports/prod-smoke.json
```

本地完整套件（先导入 seed 账号并启动后端）：

```bash
mysql -h127.0.0.1 -uroot -p cloudland < testing/api/data/seed/seed_test_accounts.sql

npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.local.postman_environment.json \
  --folder "00 - Public Smoke & Contract" \
  --folder "01 - Auth & Session" \
  --folder "02 - Authorization & Security"
```

写操作会改库，仅在本地专用环境执行：

```bash
npx newman run postman/Cloudland.postman_collection.json \
  -e postman/Cloudland.local.postman_environment.json \
  --folder "03 - Land (Write - Local only)" \
  --folder "04 - Product (Write - Local only)" \
  --folder "05 - Order" \
  --folder "06 - Trolley"
```

## 5. 本次执行结果

生产只读（排除当前 `DOWN` 的 Health 端点）：

| 指标 | 结果 |
| --- | --- |
| 请求 | 6 |
| 失败请求 | 0 |
| 断言 | 25 |
| 失败断言 | 0 |
| 平均响应 | 88ms |

单独执行 Health 时，生产 Actuator 当前返回 `503 {"status":"DOWN"}`；测试会明确断言 `HTTP 200` 与 `status=UP` 失败，这是真实的健康状态，不是脚本错误。

## 6. 与其他测试的关系

- Postman/Newman：可读、可共享、可手工回放的接口资产 + 冒烟。
- `testing/api`（pytest）：深度回归、并发、支付回调验签。
- `testing/e2e`（Playwright）：真实浏览器交互。
