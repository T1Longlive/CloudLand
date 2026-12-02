"""订单接口用例（OrderController）。

订单是"越权"风险最高的模块：查询入参是 `@RequestBody User`，userId 由调用方给。
后端在 Service 层用 currentUserId() 强制覆盖，所以这里重点验证这个覆盖是否真的生效。

写路径（下单/删单）会扣库存、锁土地，属于不可逆副作用：
统一使用 conftest 里的 product_order_sandbox / land_order_sandbox，
由 admin 接口现建独占数据、用例结束自动回滚，不碰共享库里的任何一条记录。
"""
import allure
import pytest


@allure.feature("订单")
class TestMyOrders:
    @allure.story("我的订单返回列表")
    @pytest.mark.smoke
    @pytest.mark.p0
    def test_my_orders_returns_list(self, customer):
        resp = customer.order.my_orders(692)
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 10004
        assert isinstance(body["data"], list), (
            f"我的订单应返回数组，实际 {type(body['data']).__name__}：{resp.text[:200]}"
        )

    @allure.story("客户传他人 id 无效")
    @pytest.mark.p0
    def test_customer_id_is_overridden_by_login_state(self, customer):
        """客户无论传谁的 id，拿到的都必须是自己那份订单。

        不变量（恒等式）而不是具体条数：这库里历史订单引用的产品大多已删除，
        Service 层会 `continue` 跳过，导致返回空数组。
        所以这里断言"三次请求结果完全一致"，而不是断言"有多少条"——
        数据结构变了它不会误报，但一旦后端开始信任请求体里的 id，立刻会红。
        """
        own = customer.order.my_orders(692).json()["data"]
        admin_id = customer.order.my_orders(694).json()["data"]
        not_exist = customer.order.my_orders(99_999_999).json()["data"]

        assert own == admin_id, (
            "客户传管理员 id 后返回的订单与自己的不同，说明请求体里的 userId 被信任了（越权）"
        )
        assert own == not_exist, (
            "客户传不存在的 userId 后返回结果发生变化，说明 userId 未被登录态覆盖"
        )

    @allure.story("员工可按任意 userId 查询")
    @pytest.mark.p1
    def test_staff_can_query_any_user(self, employee):
        """员工/管理员是客服角色，需要按用户查订单（后台订单页），因此不被覆盖。"""
        resp = employee.order.my_orders(692)
        assert resp.status_code == 200
        assert resp.json()["code"] == 10004
        assert isinstance(resp.json()["data"], list)


@allure.feature("订单")
class TestOrderPage:
    @allure.story("后台订单分页")
    @pytest.mark.p0
    def test_order_page_structure(self, employee):
        resp = employee.order.page(page_num=1, page_size=5)
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 10004

        page = body["data"]
        for field in ("records", "total", "size", "current"):
            assert field in page, f"订单分页响应缺少字段 {field}"
        assert len(page["records"]) <= 5

    @allure.story("后台订单分页 pageSize 生效")
    @pytest.mark.p1
    def test_order_page_size_respected(self, employee):
        page = employee.order.page(page_num=1, page_size=2).json()["data"]
        assert page["size"] == 2
        assert len(page["records"]) <= 2


@allure.feature("订单")
class TestOrderWrite:
    """下单/删单的真实 DB 副作用与自动回滚。

    所有写用例都用沙箱数据：admin 现建商品/土地 → 用例独占 → teardown 删单回补后删资源。
    断言的是"不变量"（库存差、状态翻转），不依赖库里有几条历史订单。
    """

    @allure.story("产品下单按件扣库存")
    @pytest.mark.p0
    def test_product_order_decrements_stock_by_num(self, product_order_sandbox):
        box = product_order_sandbox(stock=5)
        before = box.value()

        order = box.place(num=2)

        assert order["num"] == 2
        assert order["status"] == 0, "新订单应为未支付（status=0）"
        assert box.value() == before - 2

    @allure.story("删单后库存精确回补")
    @pytest.mark.p0
    def test_delete_unpaid_order_restores_stock(self, product_order_sandbox):
        box = product_order_sandbox(stock=5)
        order = box.place(num=2)

        box.delete(order)

        assert box.value() == 5, "删单后库存应回补到初始值"
        assert box.orders() == [], "删单后订单不应再出现在我的订单里"

    @allure.story("库存不足时整单拒绝且无副作用")
    @pytest.mark.p0
    def test_insufficient_stock_rejected_without_side_effect(self, product_order_sandbox):
        box = product_order_sandbox(stock=1)
        before = box.value()

        assert box.place(num=2, expect_code=10005) is None

        assert box.value() == before, "下单失败不应改动库存"
        assert box.orders() == [], "下单失败不应产生订单"

    @allure.story("库存恰好等于下单量时允许购买")
    @pytest.mark.p1
    def test_order_exactly_consuming_stock(self, product_order_sandbox):
        box = product_order_sandbox(stock=2)

        order = box.place(num=2)

        assert order["num"] == 2
        assert box.value() == 0

    @allure.story("下架产品不能下单")
    @pytest.mark.p1
    def test_offline_product_rejected(self, product_order_sandbox):
        box = product_order_sandbox(stock=5, status=0)

        assert box.place(expect_code=10005) is None
        assert box.value() == 5
        assert box.orders() == []

    @allure.story("重复删除不会二次回补库存")
    @pytest.mark.p0
    def test_second_delete_does_not_double_restore(self, product_order_sandbox):
        box = product_order_sandbox(stock=3)
        order = box.place()

        box.delete(order)
        second = box.customer.order.delete(order["id"])

        assert second.json()["code"] == 10006, "订单已删除，再次删除应返回 DELETE_ERR"
        assert box.value() == 3, "重复删除不能把库存加两次"

    @allure.story("土地下单锁地、删单释放")
    @pytest.mark.p0
    def test_land_order_locks_and_delete_releases(self, land_order_sandbox):
        box = land_order_sandbox()

        order = box.place(num=-1)
        assert box.value() == 0, "土地下单后应锁定为 status=0"

        box.delete(order)
        assert box.value() == 1, "删单后土地应释放为 status=1"

    @allure.story("已锁定的土地不能重复下单")
    @pytest.mark.p0
    def test_locked_land_rejects_second_order(self, land_order_sandbox):
        box = land_order_sandbox()
        first = box.place(num=-1)

        assert box.place(num=-1, expect_code=10005) is None
        assert box.value() == 0, "重复下单失败不应改变锁定状态"

        box.delete(first)
        assert box.value() == 1

    @allure.story("产品已被删除的孤儿订单仍可查看、可删除")
    @pytest.mark.p0
    def test_orphan_product_order_is_readable_and_deletable(self, product_order_sandbox):
        """回归：订单引用的产品被后台删掉后，接口不能 NPE。

        现实场景：后台清理下架产品，历史订单还指向它。修复前：
        - 删这条订单会 500（`productMapper.selectById` 返回 null 后直接调 setter）；
        - 用户永远清不掉这条脏订单。
        修复后：我的订单跳过该条（没有名称/价格可展示），删除时跳过库存回补、照常删单。
        """
        box = product_order_sandbox(stock=2)
        order = box.place()

        delete_product = box.admin.product.delete([box.target_id])
        assert delete_product.json()["code"] == 10002, (
            f"前置失败：产品未能删除：{delete_product.text[:300]}"
        )

        with allure.step("孤儿订单不影响我的订单接口"):
            listed = box.customer.order.my_orders(0)
            assert listed.status_code == 200, (
                f"存在孤儿订单时我的订单返回 HTTP {listed.status_code}：{listed.text[:300]}"
            )
            assert listed.json()["code"] == 10004
            assert all(o["id"] != order["id"] for o in listed.json()["data"]), (
                "产品已删除，订单不应再出现在我的订单里"
            )

        with allure.step("孤儿订单可以被删除（修复前此处 500 NPE）"):
            deleted = box.customer.order.delete(order["id"])
            assert deleted.status_code == 200, (
                f"删除孤儿订单返回 HTTP {deleted.status_code}：{deleted.text[:300]}"
            )
            assert deleted.json()["code"] == 10002, (
                f"删除孤儿订单失败：{deleted.text[:300]}"
            )

    @allure.story("客户删他人订单被拒")
    @pytest.mark.p0
    def test_customer_cannot_delete_others_order(
        self, employee, customer, make_temp_account, sellable_product, seed_customer_id
    ):
        if sellable_product is None:
            pytest.skip("库中没有库存>=1 且上架的产品，无法造他人订单")
        create = employee.order.create(sellable_product["id"], 1, user_id=seed_customer_id)
        assert create.json()["code"] == 10001, f"员工代录订单失败：{create.text[:300]}"
        oid = customer.order.my_orders(seed_customer_id).json()["data"][0]["id"]
        attacker = make_temp_account()

        resp = attacker.api.order.delete(oid)

        assert resp.json()["code"] == 20008, (
            f"客户删他人订单应返回 20008，实际 {resp.json()['code']}"
        )
        cleanup = customer.order.delete(oid)
        assert cleanup.json()["code"] == 10002, "用例清理失败：他人订单未被所有者删除"

