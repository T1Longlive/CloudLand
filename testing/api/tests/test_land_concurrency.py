"""并发租地：同一块地只能被一个人租走。

为什么必须测并发
----------------
"先查状态、再写状态"在单线程下永远正确，并发下却会两个请求都读到 status=1，
然后都写成 0、各插一条订单 —— 一块地租给两个人。
这条用例用两个真实登录态（seed 客户 + 临时账号）同时下单来验证：
服务端必须用条件更新（UPDATE ... WHERE status=1）保证只有一个成功，
另一个拿到业务失败码，而不是靠"测试跑得慢所以没撞上"。

失败时的信息量：断言的是"结果集合恰好是 [成功, 失败]"，而不是"我知道谁会赢"。
并发下谁先谁后不确定，写死赢家会让用例本身变成随机红。
"""
import threading
from concurrent.futures import ThreadPoolExecutor

import allure
import pytest

ADD_OK = 10001
ADD_ERR = 10005


@allure.feature("订单")
class TestConcurrentLandRent:
    @allure.story("两个客户同时租同一块地：只有一个成功")
    @pytest.mark.p0
    def test_only_one_tenant_wins(self, customer, make_temp_account, land_order_sandbox):
        box = land_order_sandbox()
        other = make_temp_account()

        barrier = threading.Barrier(2)

        def rent(bundle):
            # 尽量把两个请求推到同一时刻，制造真实的竞态窗口
            barrier.wait(timeout=10)
            return bundle.order.create(box.target_id, -1)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                (customer, pool.submit(rent, customer)),
                (other.api, pool.submit(rent, other.api)),
            ]
            results = [(bundle, future.result()) for bundle, future in futures]

        def orders_on_land(bundle):
            return [
                o for o in bundle.order.my_orders(0).json()["data"]
                if o.get("pid") == box.target_id
            ]

        try:
            codes = sorted(resp.json()["code"] for _, resp in results)
            assert codes == [ADD_OK, ADD_ERR], (
                f"并发租地结果应为恰好一成一败（{[ADD_OK, ADD_ERR]}），实际 {codes}："
                + "；".join(resp.text[:160] for _, resp in results)
            )

            assert box.value() == 0, "有订单成功后土地必须处于锁定状态"

            landed = [
                o for bundle, _ in results for o in orders_on_land(bundle)
            ]
            assert len(landed) == 1, f"同一块地产生了 {len(landed)} 条订单（应为 1）"

            # 清理：删掉成功的那条，土地必须释放回可租
            winner_bundle = next(
                bundle for bundle, _ in results if orders_on_land(bundle)
            )
            cleanup = winner_bundle.order.delete(landed[0]["id"])
            assert cleanup.json()["code"] == 10002, f"清理失败：{cleanup.text[:300]}"
            assert box.value() == 1, "删单后土地应恢复可租"
        finally:
            # 断言失败时的兜底：竞态下可能已经产生两条订单，不清掉会留下孤儿数据
            for bundle, _ in results:
                for order in orders_on_land(bundle):
                    bundle.order.delete(order["id"])
