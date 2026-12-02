"""邮箱验证码链路 + JWT 载荷契约。

为什么不靠"真收邮件"验证
------------------------
后端把验证码先写 Redis 再发邮件（EmailUtils 内部 catch 了 SMTP 异常），
所以本机没有 SMTP 也能完整验证这条链路：从 Redis 取真实验证码 → 用它登录/注册。
这样测的是"验证码的生成、存储、校验、一次性消费"，而不是邮件服务器的连通性。

覆盖：
1. 发码落 Redis：6 位数字 + 5 分钟 TTL；
2. 验证码登录成功，且码被消费（不能二次使用）；
3. 错误验证码被拒，且不会误删真实验证码（否则用户输错一次就得重新发）；
4. 手机号不存在时明确返回"账号不存在"，不是 500；
5. 注册同样走验证码通道；
6. JWT 载荷带 id/phone/power —— 拦截器的权限判定完全依赖它。
"""
import base64
import json
import re

import allure
import pytest

from common.data_factory import temp_user

CUSTOMER_PHONE = "19900000001"
CODE_ERR = 30003
PHONE_NO_EXIST = 20001
REGISTER_OK = 20006
SEND_MAIL_OK = 30001
SEND_MAIL_ERR = 30002


def _decode_payload(token: str) -> dict:
    """解 JWT 的 payload 段（不验签，只读声明）。

    测试断言的是"载荷里有什么"，验签由后端在每次请求时完成；
    这里再去手写 RSA/HMAC 验签只是重复实现被测代码。
    """
    segment = token.split(".")[1]
    segment += "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(segment.encode("ascii")))


@pytest.fixture
def customer_mail(employee) -> str:
    """seed 客户的真实邮箱：验证码在 Redis 里的 key 就是这个值。"""
    records = employee.user.page({"username": "测试客户"}, page_size=5).json()["data"]["records"]
    hit = next((r for r in records if r["phone"] == CUSTOMER_PHONE), None)
    assert hit and hit.get("mail"), "seed 客户缺少邮箱，无法执行验证码链路用例"
    return hit["mail"]


@allure.feature("邮箱验证码")
class TestEmailCode:
    @allure.story("发码写入 Redis：6 位数字 + 5 分钟有效期")
    @pytest.mark.p0
    def test_send_code_stores_digit_code_with_ttl(self, anon, redis_client, customer_mail):
        redis_client.delete(customer_mail)
        try:
            resp = anon.user.send_code({"phone": CUSTOMER_PHONE})
            assert resp.status_code == 200
            assert resp.json()["code"] in (SEND_MAIL_OK, SEND_MAIL_ERR)

            code = redis_client.get(customer_mail)
            assert code and re.fullmatch(r"\d{6}", code), (
                f"Redis 里应存 6 位数字验证码，实际 {code!r}"
            )
            ttl = redis_client.ttl(customer_mail)
            assert 0 < ttl <= 300, f"验证码 TTL 应为 5 分钟内，实际 {ttl}s"
        finally:
            redis_client.delete(customer_mail)

    @allure.story("验证码登录成功且码被一次性消费")
    @pytest.mark.p0
    def test_code_login_consumes_code(self, anon, redis_client, customer_mail):
        redis_client.delete(customer_mail)
        try:
            assert anon.user.send_code({"phone": CUSTOMER_PHONE}).status_code == 200
            code = redis_client.get(customer_mail)
            assert code

            first = anon.auth.login(phone=CUSTOMER_PHONE, code=code)
            body = first.json()
            assert body["code"] == 20005, f"验证码登录应成功：{first.text[:300]}"
            assert str(body["msg"]).count(".") == 2, "登录成功应返回三段式 JWT"
            assert redis_client.exists(customer_mail) == 0, (
                "登录成功后验证码必须删除，否则同一个码可以被反复使用"
            )

            second = anon.auth.login(phone=CUSTOMER_PHONE, code=code)
            assert second.json()["code"] == CODE_ERR, (
                f"已消费的验证码再次使用必须被拒（{CODE_ERR}），实际 {second.json()['code']}"
            )
        finally:
            redis_client.delete(customer_mail)

    @allure.story("错误验证码被拒且不误删真实验证码")
    @pytest.mark.p0
    def test_wrong_code_is_rejected_without_consuming(self, anon, redis_client, customer_mail):
        redis_client.delete(customer_mail)
        try:
            assert anon.user.send_code({"phone": CUSTOMER_PHONE}).status_code == 200
            code = redis_client.get(customer_mail)
            # 避开 000000：那是测试环境的万能验证码，用它就测不到"错误"分支了
            wrong = "111111" if code != "111111" else "222222"

            resp = anon.auth.login(phone=CUSTOMER_PHONE, code=wrong)

            assert resp.json()["code"] == CODE_ERR, (
                f"错误验证码应返回 {CODE_ERR}，实际 {resp.json()['code']}"
            )
            assert redis_client.get(customer_mail) == code, (
                "输错验证码不应删除真实验证码，否则用户错一次就得重新发"
            )
        finally:
            redis_client.delete(customer_mail)

    @allure.story("手机号不存在时验证码登录返回账号不存在")
    @pytest.mark.p1
    def test_code_login_unknown_phone(self, anon):
        resp = anon.auth.login(phone="19999999999", code="123456")

        assert resp.status_code == 200, "业务失败不应是 5xx"
        assert resp.json()["code"] == PHONE_NO_EXIST, (
            f"未知手机号应返回 {PHONE_NO_EXIST}，实际 {resp.text[:200]}"
        )

    @allure.story("注册走验证码通道")
    @pytest.mark.p0
    def test_register_with_email_code(self, anon, admin, redis_client):
        user = temp_user()
        redis_client.delete(user["mail"])
        try:
            send = anon.user.send_code({"mail": user["mail"]})
            assert send.status_code == 200
            code = redis_client.get(user["mail"])
            assert code, "注册前未生成验证码"

            register = anon.auth.register(user, code=code)
            assert register.json()["code"] == REGISTER_OK, (
                f"带验证码注册应成功：{register.text[:300]}"
            )
            assert redis_client.exists(user["mail"]) == 0, "注册成功后验证码应被消费"

            login = anon.auth.login(phone=user["phone"], password=user["password"]).json()
            assert login["code"] == 20005, f"新账号登录失败：{login}"
            cleanup_id = login["data"]["id"]
            assert admin.user.delete([cleanup_id]).json()["code"] == 10002
        finally:
            redis_client.delete(user["mail"])

    @allure.story("错误验证码不能完成注册")
    @pytest.mark.p1
    def test_register_with_wrong_code_is_rejected(self, anon, redis_client):
        user = temp_user()
        redis_client.delete(user["mail"])
        try:
            assert anon.user.send_code({"mail": user["mail"]}).status_code == 200
            real = redis_client.get(user["mail"])
            wrong = "111111" if real != "111111" else "222222"

            resp = anon.auth.register(user, code=wrong)

            assert resp.json()["code"] == CODE_ERR, (
                f"错误验证码注册应返回 {CODE_ERR}，实际 {resp.text[:200]}"
            )
            # 未注册成功：密码登录应报账号不存在
            login = anon.auth.login(phone=user["phone"], password=user["password"]).json()
            assert login["code"] == PHONE_NO_EXIST, "验证码错误却把账号注册进去了"
        finally:
            redis_client.delete(user["mail"])


@allure.feature("JWT")
class TestJwtClaims:
    @allure.story("访问令牌携带 id / phone / power")
    @pytest.mark.p0
    def test_access_token_payload_contract(self, customer_client):
        claims = _decode_payload(customer_client.token)

        assert claims.get("id"), f"JWT 缺少 id：{claims}"
        assert claims.get("phone"), f"JWT 缺少 phone：{claims}"
        assert claims.get("power") == 0, f"客户 token 的 power 应为 0：{claims}"
        assert claims.get("exp", 0) > 0, "JWT 缺少过期时间"

    @allure.story("篡改签名的令牌被拒")
    @pytest.mark.p0
    def test_tampered_signature_returns_401(self, anon, customer_client):
        header, payload, signature = customer_client.token.split(".")

        # 注意：不能改签名最后一个字符。HS256 签名是 32 字节，base64url 末位只剩填充位，
        # 换掉它解码出的字节完全一样，服务端照样验签通过（这条用例第一次就是因此假红）。
        # 改中段才能保证解码后的签名真的变了。
        index = len(signature) // 2
        flipped = "A" if signature[index] != "A" else "B"
        tampered = ".".join([
            header, payload, signature[:index] + flipped + signature[index + 1:]
        ])

        resp = anon.authz.probe("POST", "/user/page", token=tampered)

        assert resp.status_code == 401, (
            f"签名被篡改的 token 必须 401，实际 {resp.status_code}"
        )

    @allure.story("伪造提权载荷但沿用原签名：必须被验签拒绝")
    @pytest.mark.p0
    def test_forged_power_payload_is_rejected(self, anon, customer_client):
        """把 payload 里的 power 改成 2、签名保持原样 —— 这是最典型的越权伪造。

        验签必须失败（401）。如果这里返回 403/402，说明服务端"先信了载荷、再比权限"，
        等于任何人改一个 base64 字段就能当管理员。
        """
        header, payload, signature = customer_client.token.split(".")
        claims = _decode_payload(customer_client.token)
        claims["power"] = 2
        forged_payload = base64.urlsafe_b64encode(
            json.dumps(claims, separators=(",", ":")).encode("utf-8")
        ).decode("ascii").rstrip("=")
        forged = ".".join([header, forged_payload, signature])

        resp = anon.authz.probe("POST", "/user/page", token=forged)

        assert resp.status_code == 401, (
            f"伪造载荷的 token 必须验签失败（401），实际 {resp.status_code}"
        )
