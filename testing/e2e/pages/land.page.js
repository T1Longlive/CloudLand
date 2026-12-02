/**
 * 土地详情（/landInfo/:id）。
 *
 * 选择器只用"用户看得见的文字"与业务容器：土地名称、两个操作按钮。
 * 这块页面历史上把「加入预约 / 立即租用」写在同一排，按钮文案就是最好的锚点。
 */
class LandInfoPage {
  constructor(page) {
    this.page = page;
    this.name = page.locator('.landInfo-msg-1 p');
    this.rentButton = page.getByRole('button', { name: '立即租用' });
  }

  async goto(id) {
    await this.page.goto(`/landInfo/${id}`);
    await this.page.waitForLoadState('domcontentloaded');
  }

  async waitLoaded() {
    await this.rentButton.waitFor({ state: 'visible' });
  }

  async landName() {
    return (await this.name.innerText()).trim();
  }

  /** 「立即租用」= 把土地以 num=-1 加入购物车并直接跳到购物车 */
  async rentNow() {
    await this.rentButton.click();
  }
}

module.exports = { LandInfoPage };
