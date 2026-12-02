/**
 * 个人中心改密：登录 → 重置密码 → 用新密码通过接口登录成功、旧密码失效。
 *
 * 为什么用接口验证新密码：
 * 页面只会提示"修改成功，请重新登录"，原密码改没改、新密码存没存，
 * 只有真正再登录一次才知道。这一步正是手工测试最容易漏的。
 *
 * 账号用临时客户（跑完删除），绝不改 seed 账号密码——
 * 那会让所有依赖 seed 账号的用例在下一轮连坐失败。
 */
const { test, expect } = require('../fixtures');
const { MASTER_CODE } = require('../fixtures/env');
const { HomePage } = require('../pages/home.page');
const { LoginFormPage } = require('../pages/login-form.page');
const { UserPasswordPage } = require('../pages/user-password.page');

test.describe('个人中心 - 重置密码', () => {
  test('修改密码后新密码可登录，旧密码失效', async ({ page, tempCustomer, backend }) => {
    const home = new HomePage(page);
    const loginForm = new LoginFormPage(page);
    const passwordPage = new UserPasswordPage(page);
    const newPassword = 'NewPass@123456';

    // 1. 用临时账号登录
    await home.open();
    await home.openLoginForm();
    await loginForm.login({
      phone: tempCustomer.phone,
      password: tempCustomer.password,
      code: MASTER_CODE,
    });
    await expect(home.userGreeting).toContainText(tempCustomer.username);

    // 2. 个人中心 → 重置密码
    await passwordPage.goto();
    await passwordPage.changePassword({
      oldPassword: tempCustomer.password,
      newPassword,
    });

    // 3. 前端提示成功并跳回首页
    expect(await passwordPage.notificationText()).toContain('修改成功');
    await expect(page).toHaveURL(/\/$/);

    // 4. 接口层复核：新密码能登录、旧密码不能
    const withNew = await backend.loginWithPassword(tempCustomer.phone, newPassword);
    expect(withNew.code).toBe(20005);

    const withOld = await backend.loginWithPassword(tempCustomer.phone, tempCustomer.password);
    expect(withOld.code).not.toBe(20005);
  });
});
