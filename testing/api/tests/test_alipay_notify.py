"""支付宝异步通知（POST /alipay/notify）用例。

为什么这条链路必须有自动化
--------------------------
它是全站**唯一免 JWT 鉴权**的写接口：请求来自支付宝服务器，不可能带我们的 token
（免认证白名单见 WebMvcConfig.addInterceptors）。它的安全性 100% 落在 RSA2 验签上，
而验签这东西的失效方式极其安静——待签串排序错了、空值没剔除、公钥配错、
状态判断写反，都不会报异常，只会让订单永远停在"未支付"。
线上表现就是用户付了钱、后台还没收到钱。

覆盖四件事：
1. 合法签名 + TRADE_SUCCESS → 订单翻转、Redis 交易映射被消费；
2. 同一条通知重复投递 → 仍返回 success，但状态不二次变更（支付宝本来就会重试，必须幂等）；
3. 签名后篡改任一字段 → 验签失败，订单不动（防伪造通知白嫖订单）；
4. trade_status 不是 TRADE_SUCCESS → 不置为已支付。

投递一律用裸客户端（anon，不带 token）：带上 token 测的就不是真实条件了。
"""
import os

import allure
import pytest

from common.alipay_signer import build_notify_params, sign_params, signing_pair_usable

TRADE_KEY_PREFIX = "alipay:trade:"
TRADE_KEY_PATTERN = TRADE_KEY_PREFIX + "*"


def _require_signer():
    """回调用例的前置：本地私钥必须能与后端配置的公钥配对。

    CI 里由 ci.yml 现场生成一对（必然配对）；本地 .env 是真实沙箱凭据
    （应用私钥 + 支付宝平台公钥，本来就不是一对），所以本地 skip 是正常的。

    但 CI 里缺密钥**不能 skip**：那等于回调覆盖被静默阉割，比红更危险。
    """
    if signing_pair_usable():
        return
    if os.environ.get("CI"):
        pytest.fail(
            "CI 未注入可配对的 ALIPAY_PRIVATE_KEY / ALIPAY_PUBLIC_KEY，"
            "notify 用例被跳过等于这条链路没有覆盖，按失败处理"
        )
    pytest.skip(
        "本地 ALIPAY_PRIVATE_KEY / ALIPAY_PUBLIC_KEY 不是一对（应用私钥 + 支付宝平台公钥），"
        "无法自签出后端能验过的报文；CI 用现场生成的一对密钥跑这条用例"
    )


def _order_of(customer, order_id):
    """取自己的订单 VO（前台接口按登录态过滤，body 里的 id 会被覆盖）。"""
    records = customer.order.my_orders(0).json()["data"]
    hit = next((r for r in records if r["id"] == order_id), None)
    assert hit is not None, f"订单 {order_id} 不在当前用户的订单列表里"
    return hit


def _new_trade_no(redis_client, before):
    """从"下单+发起支付"新增的 Redis 键里取出交易号。"""
    new_keys = set(redis_client.keys(TRADE_KEY_PATTERN)) - before
    assert len(new_keys) == 1, f"应新增恰好一个交易映射，实际 {new_keys}"
    return new_keys.pop()[len(TRADE_KEY_PREFIX):]


def _create_unpaid_order_with_trade_mapping(box, redis_client):
    """在沙箱里造一条未支付订单并发起支付，返回 (order_id, out_trade_no)。

    为什么不直接把映射写进 Redis：映射由 `saveTradeMapping` 写入，里面有归属校验。
    手工塞 Redis 等于绕过被测代码，测出来的"通"没有意义。

    为什么不在用例末尾手工删单：回调用例会先把订单改成已支付，而删已支付订单
    只做软删（del=1），库存不会回补 —— 那样每跑一次就永久吃掉共享产品的一件库存。
    这里统一交给 OrderSandbox.rollback：先删单，再按快照强制恢复库存，最后删产品。
    """
    before = set(redis_client.keys(TRADE_KEY_PATTERN))

    order = box.place()
    assert order is not None, "沙箱下单失败，无法构造待支付订单"
    order_id = order["id"]

    pay = box.customer.pay.pay([order_id])
    assert pay.json()["code"] == 10001, f"发起支付失败：{pay.text[:300]}"

    new_keys = set(redis_client.keys(TRADE_KEY_PATTERN)) - before
    assert len(new_keys) == 1, f"应新增恰好一个交易映射，实际 {new_keys}"
    out_trade_no = new_keys.pop()[len(TRADE_KEY_PREFIX):]
    return order_id, out_trade_no


@allure.feature("支付回调")
class TestAlipayNotify:
    @allure.story("合法回调置为已支付，且重复投递幂等")
    @pytest.mark.p0
    def test_notify_marks_order_paid_and_is_idempotent(
        self, customer, anon, product_order_sandbox, redis_client
    ):
        _require_signer()
        box = product_order_sandbox(stock=1, price=1.0)

        before = set(redis_client.keys(TRADE_KEY_PATTERN))
        try:
            order_id, out_trade_no = _create_unpaid_order_with_trade_mapping(box, redis_client)
            params = sign_params(
                build_notify_params(out_trade_no, total_amount=str(box.price))
            )

            with allure.step("裸客户端投递（不带 token）→ 返回 success"):
                first = anon.pay.notify(params)
                assert first.status_code == 200, (
                    f"回调应免认证可访问，实际 HTTP {first.status_code}：{first.text[:200]}"
                )
                assert first.text.strip() == "success", (
                    f"合法回调应返回 success（支付宝只认这个字符串），实际 {first.text[:200]!r}"
                )

            with allure.step("订单翻转为已支付，支付时间落库"):
                paid = _order_of(customer, order_id)
                assert paid["status"] == 1, f"订单应变为已支付（status=1），实际 {paid['status']}"
                assert paid["payTime"], "支付时间未写入"

            with allure.step("交易映射被消费，不能重复使用"):
                assert not redis_client.exists(TRADE_KEY_PREFIX + out_trade_no), (
                    "回调成功后应删除交易映射，否则同一笔交易号可被反复使用"
                )

            with allure.step("同一条通知再投一次：仍返回 success，状态不二次变更"):
                # 支付宝对未收到 success 的通知会重试，网络抖动也会重投，
                # 所以"重复投递"是常态而不是异常。这里断言的是幂等，不是"拒绝"。
                second = anon.pay.notify(params)
                assert second.text.strip() == "success", (
                    f"重复通知也应返回 success（否则支付宝会一直重试），实际 {second.text[:200]!r}"
                )
                again = _order_of(customer, order_id)
                assert again["status"] == 1
                assert again["payTime"] == paid["payTime"], "重复通知改动了支付时间，回调不幂等"
        finally:
            for key in set(redis_client.keys(TRADE_KEY_PATTERN)) - before:
                redis_client.delete(key)

    @allure.story("签名后被篡改的通知被拒绝")
    @pytest.mark.p0
    def test_notify_rejects_tampered_payload(
        self, customer, anon, product_order_sandbox, redis_client
    ):
        _require_signer()
        box = product_order_sandbox(stock=1, price=1.0)

        before = set(redis_client.keys(TRADE_KEY_PATTERN))
        try:
            order_id, out_trade_no = _create_unpaid_order_with_trade_mapping(box, redis_client)
            # 关键动作：先签，再改。改完签名就对不上了——这是"伪造通知"的最小形态。
            signed = build_notify_params(
                out_trade_no, total_amount=str(box.price)
            )
            tampered = sign_params(signed)
            tampered["total_amount"] = "0.01"
            # 防呆：如果签名的原值本来就是 0.01，"篡改"就成了空操作，
            # 用例会静默退化成"再投一次合法通知"。这条断言就是为了让那种情况不成立。
            assert tampered["total_amount"] != signed["total_amount"], (
                "篡改值与原值相同，用例没有真正构造出被改过的报文"
            )

            resp = anon.pay.notify(tampered)

            assert resp.text.strip() == "failure", (
                f"篡改后的回调必须验签失败，实际返回 {resp.text[:200]!r}"
            )
            assert _order_of(customer, order_id)["status"] == 0, "验签失败却把订单改成了已支付"
            assert redis_client.exists(TRADE_KEY_PREFIX + out_trade_no), (
                "验签失败不应消费交易映射，否则用户付了款也无法再回调"
            )
        finally:
            for key in set(redis_client.keys(TRADE_KEY_PATTERN)) - before:
                redis_client.delete(key)

    @allure.story("非 TRADE_SUCCESS 通知不置为已支付")
    @pytest.mark.p1
    def test_notify_ignores_non_success_status(
        self, customer, anon, product_order_sandbox, redis_client
    ):
        _require_signer()
        box = product_order_sandbox(stock=1, price=1.0)

        before = set(redis_client.keys(TRADE_KEY_PATTERN))
        try:
            order_id, out_trade_no = _create_unpaid_order_with_trade_mapping(box, redis_client)
            # 签名合法、状态还没成功：这才是"提前到货"的通知，必须被忽略而不是被信任。
            params = sign_params(
                build_notify_params(out_trade_no, trade_status="WAIT_BUYER_PAY")
            )

            resp = anon.pay.notify(params)

            assert resp.text.strip() == "failure", (
                f"非 TRADE_SUCCESS 应返回 failure，实际 {resp.text[:200]!r}"
            )
            assert _order_of(customer, order_id)["status"] == 0, "未成功交易把订单标成了已支付"
        finally:
            for key in set(redis_client.keys(TRADE_KEY_PATTERN)) - before:
                redis_client.delete(key)


@allure.feature("支付回调")
class TestPostPaymentState:
    """支付成功之后的资源状态：这是对账时最容易出错、也最难事后修复的一段。"""

    @allure.story("产品订单支付后：库存不二次扣减，删单为软删")
    @pytest.mark.p0
    def test_paid_product_order_state_is_consistent(
        self, customer, anon, product_order_sandbox, redis_client
    ):
        _require_signer()
        box = product_order_sandbox(stock=2, price=1.0)
        before = set(redis_client.keys(TRADE_KEY_PATTERN))
        try:
            order_id, out_trade_no = _create_unpaid_order_with_trade_mapping(box, redis_client)
            stock_after_order = box.value()
            assert stock_after_order == 1, "下单时就该扣掉 1 件库存"

            params = sign_params(
                build_notify_params(out_trade_no, total_amount=str(box.price))
            )
            assert anon.pay.notify(params).text.strip() == "success"

            paid = _order_of(customer, order_id)
            assert paid["status"] == 1 and paid["payTime"], "支付回调未正确落库"

            with allure.step("回调只改状态，不能再扣一次库存"):
                assert box.value() == stock_after_order, (
                    f"回调后库存从 {stock_after_order} 变成 {box.value()}，存在重复扣减"
                )

            with allure.step("删除已支付订单：软删（列表隐藏），库存不回补"):
                deleted = customer.order.delete(order_id)
                assert deleted.json()["code"] == 10002, f"删单失败：{deleted.text[:300]}"
                listed = customer.order.my_orders(0).json()["data"]
                assert all(o["id"] != order_id for o in listed), "软删后不应出现在我的订单"
                assert box.value() == stock_after_order, "已支付订单删单不应回补库存"

            with allure.step("后台仍能查到这条历史订单（记录未被物理删除）"):
                records = box.admin.order.page({"id": order_id}).json()["data"]["records"]
                assert any(r["id"] == order_id for r in records), (
                    "已支付订单被物理删除，对账时无法追溯"
                )
        finally:
            for key in set(redis_client.keys(TRADE_KEY_PATTERN)) - before:
                redis_client.delete(key)

    @allure.story("土地订单支付后：土地保持不可再租")
    @pytest.mark.p0
    def test_paid_land_order_keeps_land_locked(
        self, customer, anon, land_order_sandbox, redis_client
    ):
        _require_signer()
        box = land_order_sandbox()
        before = set(redis_client.keys(TRADE_KEY_PATTERN))
        try:
            order = box.place(num=-1)
            pay = box.customer.pay.pay([order["id"]])
            assert pay.json()["code"] == 10001, f"发起支付失败：{pay.text[:300]}"
            out_trade_no = _new_trade_no(redis_client, before)

            params = sign_params(build_notify_params(out_trade_no, total_amount="10.0"))
            assert anon.pay.notify(params).text.strip() == "success"

            assert _order_of(customer, order["id"])["status"] == 1
            assert box.value() == 0, "支付成功后土地仍是锁定状态（租约生效）"

            deleted = box.customer.order.delete(order["id"])
            assert deleted.json()["code"] == 10002
        finally:
            for key in set(redis_client.keys(TRADE_KEY_PATTERN)) - before:
                redis_client.delete(key)
