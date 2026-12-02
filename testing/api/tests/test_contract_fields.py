"""字段级契约用例：锁死 JSON 线上的字段名。

为什么需要这一层
----------------
实体/DTO 里写的是 `pId` / `aId`，Jackson 默认命名策略把它们序列化成 `pid` / `aid`。
前端（Vue）读的正是小写形式；一旦有人给字段加 `@JsonProperty("pId")`、
换命名策略、或把 Lombok 的 `@Data` 换成手写 getter 并把大小写写错，
接口本身不会报错、单元测试也不会红 —— 只有页面上的"用地联系人/产品"整块变空。

所以这里不看业务值，只看"键名集合"：
- 该出现的必须出现；
- 不该出现的（驼峰旧写法）必须不存在，避免同时下发两份含义相同的字段，
  让前端不知道该信哪个。
"""
import allure
import pytest

# 每个 VO 在 JSON 上的必选键（与前端组件实际读取的字段一致）
_PRODUCT_KEYS = {
    "id", "productName", "description", "ordered", "price",
    "status", "num", "img", "customerAUsername", "aid", "customerAPhone",
}
_LAND_KEYS = {
    "id", "landName", "landType", "description", "address", "ordered",
    "price", "aid", "status", "area", "employeeId", "detailedAddress",
}
_ORDER_KEYS = {
    "id", "pid", "num", "uid", "createTime", "payTime", "status",
    "productName", "img", "price", "del",
}


def _first_record(resp, what: str) -> dict:
    body = resp.json()
    assert body["code"] == 10004, f"{what}接口返回异常：{resp.text[:300]}"
    records = body["data"]["records"]
    if not records:
        pytest.skip(f"库里没有{what}数据，无法做字段契约断言")
    return records[0]


@allure.feature("字段契约")
class TestWireFieldNames:
    @allure.story("产品列表：aId 序列化为 aid")
    @pytest.mark.p0
    def test_product_record_field_names(self, anon):
        record = _first_record(anon.product.page(page_size=1), "产品")

        missing = _PRODUCT_KEYS - set(record)
        assert not missing, f"产品记录缺少字段 {sorted(missing)}，实际键：{sorted(record)}"

        for legacy in ("aId", "pId", "uid", "PID"):
            assert legacy not in record, (
                f"产品记录不应出现 {legacy!r}（线上契约是小写 aid），"
                f"实际键：{sorted(record)}"
            )

    @allure.story("土地列表：aId 序列化为 aid")
    @pytest.mark.p0
    def test_land_record_field_names(self, anon):
        record = _first_record(anon.land.page(page_size=1), "土地")

        missing = _LAND_KEYS - set(record)
        assert not missing, f"土地记录缺少字段 {sorted(missing)}，实际键：{sorted(record)}"

        for legacy in ("aId", "pId", "aid_", "AId"):
            assert legacy not in record, (
                f"土地记录不应出现 {legacy!r}（线上契约是小写 aid），"
                f"实际键：{sorted(record)}"
            )

    @allure.story("订单：pId/uId 序列化为 pid/uid")
    @pytest.mark.p0
    def test_order_record_field_names(self, employee):
        record = _first_record(employee.order.page(page_num=1, page_size=1), "订单")

        missing = _ORDER_KEYS - set(record)
        assert not missing, f"订单记录缺少字段 {sorted(missing)}，实际键：{sorted(record)}"

        for legacy in ("pId", "uId", "userId", "productId"):
            assert legacy not in record, (
                f"订单记录不应出现 {legacy!r}（线上契约是 pid/uid），"
                f"实际键：{sorted(record)}"
            )

    @allure.story("下单请求同样只认小写 pid")
    @pytest.mark.p1
    def test_order_create_binds_lowercase_pid(self, product_order_sandbox):
        """请求侧契约：前端发的是小写 pid，服务端必须能绑定出正确的产品。

        与 test_order.py 的区别：那边验业务（扣库存），这里验"绑定"本身 ——
        若有人给字段加别名，读路径可能正常、写路径却把产品当 null，库存照扣但订单挂错。
        断言 pid 回读等于下单目标，是最直接的绑定证据。
        """
        box = product_order_sandbox(stock=2)
        order = box.place()

        assert order["pid"] == box.target_id, (
            f"订单 pid 应为 {box.target_id}，实际 {order.get('pid')}；"
            f"说明小写 pid 未被正确绑定"
        )
