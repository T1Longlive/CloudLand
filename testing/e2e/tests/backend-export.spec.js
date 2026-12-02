/**
 * 后台导出链路：管理员登录 → 产品订单页 → 点击导出 → 浏览器收到 xlsx 下载。
 *
 * 为什么接口测试（test_upload_export.py）之外还要 E2E：
 * 接口测试只能证明"POST /order/download 返回了 xlsx"；
 * 证明不了"后台那个按钮真的绑定了这个接口、浏览器真的开始下载"——
 * 前端如果把 @click 写错或响应头没透传，接口是绿的、运营却导不出来。
 *
 * 只验证下载事件与文件名，不解析内容（内容正确性由接口测试负责）。
 */
const { test, expect, SEED_ACCOUNTS } = require('../fixtures');
const { MASTER_CODE } = require('../fixtures/env');
const { BackendPage } = require('../pages/backend.page');

test.describe('后台导出', () => {
  test('管理员登录后台并导出产品订单 xlsx', async ({ page }) => {
    const admin = SEED_ACCOUNTS.admin;
    const backend = new BackendPage(page);

    await backend.goto();
    await backend.login({
      phone: admin.phone,
      password: admin.password,
      code: MASTER_CODE,
    });
    await expect(backend.greeting).toContainText(admin.username);

    await backend.openProductOrders();
    const download = await backend.exportProductOrders();

    const filename = download.suggestedFilename();
    expect(filename).toContain('产品订单');
    expect(filename).toMatch(/\.xlsx$/);
  });
});
