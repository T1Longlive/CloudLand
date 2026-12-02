/**
 * 后台（/backend）。
 *
 * 后台登录表单和前台是同一个 LoginForm 组件（frond=false：只保留登录），
 * 所以沿用 data-testid="login-form" 这个契约锚点，避免两套表单的选择器漂移。
 */
class BackendPage {
  constructor(page) {
    this.page = page;
    this.loginRoot = page.getByTestId('login-form');
    this.phone = this.loginRoot.getByPlaceholder('请输入你的手机号');
    this.password = this.loginRoot.getByPlaceholder('请输入你的密码');
    this.code = this.loginRoot.getByPlaceholder('请输入你的验证码');
    this.submit = this.loginRoot.getByRole('button', { name: '登录' });
    this.greeting = page.locator('#user-msg');
  }

  async goto() {
    await this.page.goto('/backend');
    await this.page.waitForLoadState('domcontentloaded');
  }

  async login({ phone, password, code }) {
    await this.loginRoot.waitFor({ state: 'visible' });
    await this.phone.fill(phone);
    await this.password.fill(password);
    await this.code.fill(code);
    await this.submit.click();
  }

  async openProductOrders() {
    await this.page.goto('/backend/orderProduct');
    await this.page.waitForLoadState('domcontentloaded');
  }

  /**
   * 点击「产品订单导出」，返回浏览器下载对象。
   *
   * 必须用 waitForEvent('download') 包住点击：后端是流式响应，
   * 先点后等会漏掉事件。断言放在用例里（文件名/后缀）。
   */
  async exportProductOrders() {
    const button = this.page.getByRole('button', { name: /产品订单导出/ });
    await button.waitFor({ state: 'visible' });
    const [download] = await Promise.all([
      this.page.waitForEvent('download'),
      button.click(),
    ]);
    return download;
  }
}

module.exports = { BackendPage };
