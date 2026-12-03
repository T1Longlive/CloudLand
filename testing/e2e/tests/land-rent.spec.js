/**
 * 土地租赁链路：土地详情 → 立即租用 → 购物车 → 结算 → 我的订单。
 *
 * 与产品下单的区别（也正是要单独测的原因）：
 * - 土地订单 num=-1，后端走的是"把 land.status 从 1 锁到 0"而不是扣库存；
 * - 土地详情页的入口文案是「立即租用」，加购后**直接跳转购物车**，没有确认弹窗。
 * 产品链路的用例覆盖不到这两点，一旦土地分支被改坏，前台表现是"点了没反应"。
 *
 * 数据隔离：临时客户 + 临时土地，跑完即删；绝不用 seed 客户，避免历史订单干扰断言。
 */
const { test, expect } = require('../fixtures');
const { MASTER_CODE } = require('../fixtures/env');
const { HomePage } = require('../pages/home.page');
const { LoginFormPage } = require('../pages/login-form.page');
const { LandInfoPage } = require('../pages/land.page');
const { TrolleyPage } = require('../pages/trolley.page');
const { OrderPage } = require('../pages/order.page');

test.describe('土地租赁', () => {
  test('土地详情 → 立即租用 → 购物车结算 → 我的订单出现用地订单', async ({
    page,
    tempCustomer,
    stockedLand,
  }) => {
    const home = new HomePage(page);
    const loginForm = new LoginFormPage(page);
    const land = new LandInfoPage(page);
    const trolley = new TrolleyPage(page);
    const order = new OrderPage(page);

    // 登录（sessionStorage.userID 是加购的前置）
    await home.open();
    await home.openLoginForm();
    await loginForm.login({
      phone: tempCustomer.phone,
      password: tempCustomer.password,
      code: MASTER_CODE,
    });
    await expect(home.userGreeting).toContainText(tempCustomer.username);

    // 土地详情：确认加载的是造出来的那块地（防"打开了但渲染空页"的假通过）
    await land.goto(stockedLand.id);
    await land.waitLoaded();
    // 用会自动重试的断言读取名称：按钮先渲染、名称由接口回填，
    // 直接 innerText() 可能拿到空字符串（Chromium 上已复现，WebKit 恰好更快）。
    await expect(land.name).toContainText(stockedLand.landName);

    // 立即租用 → 直接进入购物车
    await land.rentNow();
    await trolley.waitLoaded();
    await expect(trolley.rowByProductName(stockedLand.landName)).toBeVisible();

    // 勾选并结算
    await trolley.selectRow(stockedLand.landName);
    await trolley.checkout();

    // 我的订单：土地订单必须出现且为未支付（土地订单的 num=-1，列表按 landName 展示）
    await order.waitLoaded();
    const orderRow = order.rowByProductName(stockedLand.landName);
    await expect(orderRow).toBeVisible();
    await expect(orderRow).toContainText('未支付');
  });
});
