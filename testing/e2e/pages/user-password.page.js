/**
 * 个人中心 - 重置密码（/user/password）。
 *
 * 三个输入框的 placeholder 互不为子串，可以直接用 placeholder 定位；
 * 结果提示走 Element UI 的 `.el-notification` 浮层（与登录提示同源）。
 */
class UserPasswordPage {
  constructor(page) {
    this.page = page;
    this.oldPassword = page.getByPlaceholder('请输入旧密码');
    this.newPassword = page.getByPlaceholder('请输入新密码');
    this.confirmPassword = page.getByPlaceholder('请再次输入新密码');
    this.submit = page.getByRole('button', { name: '确定' });
    this.notification = page.locator('.el-notification');
  }

  async goto() {
    await this.page.goto('/user/password');
    await this.oldPassword.waitFor({ state: 'visible' });
  }

  async changePassword({ oldPassword, newPassword }) {
    await this.oldPassword.fill(oldPassword);
    await this.newPassword.fill(newPassword);
    await this.confirmPassword.fill(newPassword);
    await this.submit.click();
  }

  async notificationText() {
    await this.notification.first().waitFor({ state: 'visible' });
    return (await this.notification.first().innerText()).replace(/\s+/g, ' ').trim();
  }
}

module.exports = { UserPasswordPage };
