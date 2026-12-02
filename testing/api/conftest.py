"""pytest 夹具集中定义处。

夹具的唯一目的：把"准备环境"从用例里挤出去，让用例只剩"输入 → 断言"。

作用域（scope）怎么选：
- session：整个测试会话只建一次。HttpClient / 已登录客户端都用它，
  因为登录一次拿到的 token 可以给几十条用例复用，不必每条都重新登录。
- function（默认）：每条用例一份，用于会被用例修改的数据（如临时账号）。

注意：session 级夹具里的客户端如果被某条用例"改坏了"（比如改了 token 或 header），
会影响后续所有用例。所以这里每个角色都单独一个 client，互不干扰。
"""
import logging
import os
import re
import uuid

import pytest
import redis

from common.config import SEED_ACCOUNTS, settings
from common.data_factory import temp_user
from common.http_client import HttpClient
from services import ServiceBundle
from services.auth_service import AuthService

logger = logging.getLogger(__name__)


def _build_client() -> HttpClient:
    return HttpClient(settings.base_url, settings.timeout)


# ---------- 裸客户端与认证对象 ----------
@pytest.fixture(scope="session")
def api():
    """未登录的裸客户端：给登录、注册这类免认证接口用。"""
    client = _build_client()
    yield client
    client.session.close()


@pytest.fixture(scope="session")
def auth(api) -> AuthService:
    """认证业务对象，绑定在裸客户端上（test_auth.py 使用）。"""
    return AuthService(api)


@pytest.fixture(scope="session")
def anon():
    """未登录状态下的全套业务对象。"""
    client = _build_client()
    yield ServiceBundle(client)
    client.session.close()


# ---------- 三种角色的登录态 ----------
@pytest.fixture(scope="session")
def customer_client():
    """已登录的客户账号客户端（power=0）。"""
    client = _build_client()
    AuthService(client).login_as("customer")
    yield client
    client.session.close()


@pytest.fixture(scope="session")
def employee_client():
    """已登录的员工账号客户端（power=1）。"""
    client = _build_client()
    AuthService(client).login_as("employee")
    yield client
    client.session.close()


@pytest.fixture(scope="session")
def admin_client():
    """已登录的管理员账号客户端（power=2）。"""
    client = _build_client()
    AuthService(client).login_as("admin")
    yield client
    client.session.close()


@pytest.fixture(scope="session")
def customer(customer_client):
    return ServiceBundle(customer_client)


@pytest.fixture(scope="session")
def employee(employee_client):
    return ServiceBundle(employee_client)


@pytest.fixture(scope="session")
def admin(admin_client):
    return ServiceBundle(admin_client)


@pytest.fixture(scope="session")
def seed_customer():
    """seed 客户账号的原始数据，供需要 phone/password 的用例直接取用。"""
    return SEED_ACCOUNTS["customer"]


@pytest.fixture(scope="session")
def redis_client():
    """直连 Redis：仅用于支付交易映射的 TTL 断言与清理。

    protocol=2 是刻意的：redis-py 6.x 默认 RESP3 会发 HELLO，本地 Redis 不支持。
    """
    client = redis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password,
        db=settings.redis_db,
        protocol=2,
        decode_responses=True,
    )
    yield client
    client.close()


@pytest.fixture(scope="session")
def mysql_conn():
    """直连 MySQL：只用于沙箱回滚时物理删除已支付订单。

    为什么必须直连：删除已支付订单的接口只做软删（del=1，保留财务痕迹），
    这是正确的业务行为，但测试造出的已支付订单不能永久留在库里 ——
    沙箱随后会删除自建产品，订单就变成"指向不存在产品的孤儿"，每跑一次多一条。
    订单 id 完全由本进程创建，按主键删除不会误伤真实数据。

    环境变量缺失（如只跑本地接口测试）时降级为 None：清理退回 API 方式，
    只留下可接受的软删记录，不会让用例失败。
    """
    match = re.match(r"jdbc:mysql://([^:/?]+):(\d+)/([^?]+)", os.environ.get("DB_URL", ""))
    if not match:
        logger.warning("未配置 DB_URL，跳过已支付订单的物理清理")
        yield None
        return
    try:
        import pymysql

        conn = pymysql.connect(
            host=match.group(1),
            port=int(match.group(2)),
            database=match.group(3),
            user=os.environ.get("DB_USERNAME", "root"),
            password=os.environ.get("DB_PASSWORD", ""),
            charset="utf8mb4",
            autocommit=True,
        )
    except Exception as exc:
        logger.warning("数据库直连不可用，跳过已支付订单的物理清理：%s", exc)
        yield None
        return
    yield conn
    conn.close()


@pytest.fixture(scope="session")
def seed_customer_id(employee):
    """seed 客户的真实 id（动态查，不硬编码自增 id）。"""
    records = employee.user.page({"username": "测试客户"}, page_size=5).json()["data"]["records"]
    assert records, "seed 客户账号不存在，无法执行依赖其 id 的用例"
    return records[0]["id"]


def _seed_user_id(employee, username: str) -> int:
    """按用户名取 seed 账号 id：自增 id 每台机器都不同，只能动态查。"""
    records = employee.user.page({"username": username}, page_size=5).json()["data"]["records"]
    hit = next((r for r in records if r["username"] == username), None)
    assert hit, f"seed 账号 {username} 不存在，请先执行 seed_test_accounts.sql"
    return hit["id"]


@pytest.fixture(scope="session")
def seed_admin_id(employee) -> int:
    """管理员 id：产品/土地的 a_id 是外键，必须指向真实用户。"""
    return _seed_user_id(employee, "测试管理员")


@pytest.fixture(scope="session")
def seed_employee_id(employee) -> int:
    """员工 id：土地必须挂代理人，否则列表/详情 SQL 的 INNER JOIN 会查不出来。"""
    return _seed_user_id(employee, "测试员工")


# ---------- 可写业务数据（动态挑选，挑不到就 skip 而不是硬造脏数据） ----------
@pytest.fixture
def sellable_product(anon):
    """库存 >=1 且上架的产品；支付/回调等只读用例的前置。

    有意保留"挑一条现成数据"：这些用例只读不下单，不需要独占数据。
    需要写库的下单链路请用 product_order_sandbox / land_order_sandbox。
    """
    records = anon.product.page(page_size=50).json()["data"]["records"]
    return next((r for r in records if (r.get("num") or 0) >= 1 and r.get("status") == 1), None)


# ---------- 真实业务数据 id（动态取，不硬编码） ----------
# 硬编码 id 的用例在别人机器上必挂：库一导入，自增 id 就变了。
# 这里通过公开分页接口拿"当前库里真实存在的第一条"，保证用例可移植。
@pytest.fixture(scope="session")
def first_land_id(anon) -> int:
    records = anon.land.page().json()["data"]["records"]
    assert records, "库里没有任何土地数据，无法执行依赖土地 id 的用例"
    return records[0]["id"]


@pytest.fixture(scope="session")
def first_product_id(anon) -> int:
    records = anon.product.page().json()["data"]["records"]
    assert records, "库里没有任何产品数据，无法执行依赖产品 id 的用例"
    return records[0]["id"]


# ---------- 临时账号（function 级，用完自动删） ----------
class TempAccount:
    """一个新注册的临时账号，带上它自己的登录态。

    为什么要 function 级：这类账号会被用例修改（禁用、改权限、改资料），
    如果 session 级共享，前一条用例把它禁了，后面全部连坐。
    """

    def __init__(self, user: dict, account_id: int, token: str, bundle: ServiceBundle):
        self.user = user
        self.id = account_id
        self.token = token
        self.api = bundle  # 该账号自己的登录态

    @property
    def phone(self) -> str:
        return self.user["phone"]

    @property
    def password(self) -> str:
        return self.user["password"]


@pytest.fixture
def make_temp_account(anon, admin):
    """临时账号工厂：调用一次造一个，用例结束后统一按创建顺序删除。

    为什么是工厂而不是单个夹具：
    越权类用例需要"两个人"（攻击者和受害者）。如果夹具只能造一个，
    就只能去改 seed 账号当受害者 —— 那是把只读数据写坏了，
    下一个跑用例的人会莫名失败。宁可多造一个用完即删的账号。

    清理走 API（DELETE /user）而不是直连数据库：
    - 不引入 pymysql 依赖，也不用在测试里存数据库口令；
    - 顺带把"删除用户"这条链路也跑了一遍，等于免费的连通性验证。
    """
    created = []

    def _make(**overrides):
        """造一个临时账号；overrides 会覆盖默认字段（如 power=2 做提权测试）。"""
        user = temp_user()
        user.update(overrides)

        register_resp = anon.auth.register(user)
        assert register_resp.json()["code"] == 20006, (
            f"临时账号注册失败，后续用例无法执行：{register_resp.text[:300]}"
        )

        client = _build_client()
        bundle = ServiceBundle(client)
        login_resp = bundle.auth.login(phone=user["phone"], password=user["password"])
        body = login_resp.json()
        assert body["code"] == 20005, f"临时账号登录失败：{login_resp.text[:300]}"
        bundle.client.token = body["msg"]

        account = TempAccount(user, body["data"]["id"], body["msg"], bundle)
        created.append(account)
        return account

    yield _make

    for account in created:
        account.api.client.session.close()
        try:
            resp = admin.user.delete([account.id])
            if resp.json().get("code") != 10002:
                logger.warning("临时账号 %s 清理失败：%s", account.phone, resp.text[:200])
        except Exception as exc:  # 清理异常不能吃掉测试结果
            logger.warning("临时账号 %s 清理异常：%s", account.phone, exc)


@pytest.fixture
def temp_account(make_temp_account):
    """单个临时账号（最常用的情况）。"""
    return make_temp_account()


# ---------- 下单沙箱：独占商品/土地 + 自动回滚 ----------
# 业务码（与 Code.java 对应），只收敛写路径用到的几个
_ADD_OK = 10001
_DELETE_OK = 10002
_DELETE_ERR = 10006


def _find_product_id(service, name: str) -> int:
    """新增产品接口只返回 null data，只能按唯一名称回查 id。"""
    records = service.product.page({"productName": name}, page_size=10).json()["data"]["records"]
    hit = next((r for r in records if r["productName"] == name), None)
    assert hit, f"产品已创建但回查不到：{name}"
    return hit["id"]


class OrderSandbox:
    """下单沙箱：独占商品/土地 + 订单账本，退出时自动回滚。

    为什么不能"挑一条现成数据边测边改"
    ----------------------------------
    下单会扣 product.num、把 land.status 置 0，是不可逆的写副作用。
    一旦用例中途失败（断言挂了、进程被杀），手写的回补代码根本不会执行，
    留下的脏数据会影响后面的用例和手工验证。

    回滚顺序（顺序错了会留下半截状态）：
        1. 删订单：未支付订单走硬删，服务端自己回补库存 / 释放土地；
        2. 物理清账：已支付订单只被软删（del=1），按主键直接清掉，
           否则沙箱删产品后它们会变成孤儿订单，越跑越多；
        3. 快照兜底：按初始快照强制把 num/status 改回去；
        4. 删自建资源：商品/土地由 admin 接口现建现删，图片与压缩包一并清理。

    订单 id 用"下单前后的 id 差集"定位，而不是取 my_orders()[0]：
    后者依赖排序，库里历史订单一多就会拿错单。
    """

    def __init__(self, *, kind, target_id, initial, customer, admin, name, price=None, db=None):
        self.kind = kind  # "product" | "land"
        self.target_id = target_id
        self.initial = dict(initial)
        self.name = name
        self.customer = customer
        self.admin = admin
        # 产品单价：支付/回调用例构造 total_amount 时要用，避免再去查一次详情
        self.price = price
        # 可选的 MySQL 连接：已支付订单只能靠它物理清理（接口删除是软删）
        self.db = db
        self._created_order_ids = []

    # ---------- 读 ----------
    @property
    def expected(self) -> float:
        key = "num" if self.kind == "product" else "status"
        return float(self.initial[key])

    def value(self) -> float:
        """当前库存（产品）或状态（土地）。"""
        if self.kind == "product":
            return float(self.admin.product.get_by_id(self.target_id).json()["data"]["num"])
        return float(self.admin.land.get_by_id(self.target_id).json()["data"]["status"])

    def _my_orders(self):
        return self.customer.order.my_orders(0).json()["data"]

    @staticmethod
    def _pid_of(order):
        # Jackson 把 getPId() 序列化成 pid（同 aId -> aid 的坑），两个都兜住
        return order.get("pid", order.get("pId"))

    def orders(self):
        """当前沙箱资源上的有效订单（已支付软删的不会出现在列表里）。"""
        return [o for o in self._my_orders() if self._pid_of(o) == self.target_id]

    # ---------- 写 ----------
    def place(self, num: int = 1, *, expect_code: int = _ADD_OK):
        """下单。

        expect_code 用于反向用例（库存不足/土地已锁）：即使后端错误地创建了订单，
        也会被记进账本，保证 teardown 能清掉。
        """
        before = {o["id"] for o in self._my_orders()}
        resp = self.customer.order.create(self.target_id, num)
        body = resp.json()
        fresh = [o for o in self._my_orders()
                 if o["id"] not in before and self._pid_of(o) == self.target_id]
        self._created_order_ids.extend(o["id"] for o in fresh)

        assert body.get("code") == expect_code, (
            f"期望业务码 {expect_code}，实际 {body.get('code')}：{resp.text[:300]}"
        )
        if not fresh:
            return None
        return max(fresh, key=lambda o: o["id"])

    def delete(self, order: dict):
        resp = self.customer.order.delete(order["id"])
        assert resp.json().get("code") == _DELETE_OK, (
            f"删单失败：{resp.text[:300]}"
        )
        return resp

    # ---------- 回滚 ----------
    def _purge_orders(self):
        """物理删除本沙箱创建的订单（含已支付软删的）。"""
        if not self.db or not self._created_order_ids:
            return
        try:
            with self.db.cursor() as cur:
                cur.executemany(
                    "DELETE FROM order2 WHERE id = %s",
                    [(order_id,) for order_id in self._created_order_ids],
                )
        except Exception as exc:  # 清不掉只警告：不能把测试结果变成基础设施问题
            logger.warning("沙箱 %s 订单物理清理失败：%s", self.name, exc)

    def rollback(self):
        for order_id in list(self._created_order_ids):
            try:
                resp = self.customer.order.delete(order_id)
                if resp.json().get("code") not in (_DELETE_OK, _DELETE_ERR):
                    logger.warning("沙箱订单 %s 回滚失败：%s", order_id, resp.text[:200])
            except Exception as exc:  # 清理异常不能吃掉测试结果
                logger.warning("沙箱订单 %s 回滚异常：%s", order_id, exc)
        self._purge_orders()
        self._created_order_ids.clear()

        try:
            if self.value() != self.expected:
                self._force_restore()
                logger.warning("沙箱 %s 退出时状态漂移，已按快照强制恢复", self.name)
        except Exception as exc:
            logger.warning("沙箱 %s 状态兜底失败：%s", self.name, exc)

        try:
            if self.kind == "product":
                self.admin.product.delete([self.target_id])
            else:
                self.admin.land.delete([self.target_id])
        except Exception as exc:
            logger.warning("沙箱 %s 自建资源删除失败：%s", self.name, exc)

    def _force_restore(self):
        if self.kind == "product":
            self.admin.product.update({"id": self.target_id, "num": self.expected})
        else:
            self.admin.land.update({"id": self.target_id, "status": int(self.expected)})


@pytest.fixture
def product_order_sandbox(customer, admin, seed_admin_id, mysql_conn):
    """产品下单沙箱工厂：`product_order_sandbox(stock=5)` 返回一个 OrderSandbox。"""
    sandboxes = []

    def _make(stock: int = 3, status: int = 1, price: float = 1.0) -> OrderSandbox:
        name = f"下单沙箱-{uuid.uuid4().hex[:8]}"
        resp = admin.product.create({
            "productName": name,
            "description": "下单沙箱造数，用完即删",
            "ordered": 0,
            "price": price,
            "status": status,
            "aId": seed_admin_id,
            "num": stock,
            "img": "",
        })
        assert resp.json().get("code") == _ADD_OK, f"造产品失败：{resp.text[:300]}"
        sandbox = OrderSandbox(
            kind="product",
            target_id=_find_product_id(admin, name),
            initial={"num": stock},
            customer=customer,
            admin=admin,
            name=name,
            price=price,
            db=mysql_conn,
        )
        sandboxes.append(sandbox)
        return sandbox

    yield _make

    for sandbox in reversed(sandboxes):
        sandbox.rollback()


@pytest.fixture
def land_order_sandbox(customer, admin, seed_admin_id, seed_employee_id, mysql_conn):
    """土地下单沙箱工厂：`land_order_sandbox()` 返回一个 OrderSandbox。"""
    sandboxes = []

    def _make(status: int = 1) -> OrderSandbox:
        name = f"下单沙箱-{uuid.uuid4().hex[:8]}"
        resp = admin.land.create({
            "landName": name,
            "landType": 1,
            "description": "下单沙箱造数，用完即删",
            "address": "510000,510100,510101",
            "ordered": 100,
            "price": 10.0,
            "aId": seed_admin_id,
            "status": status,
            "area": 100.0,
            "employeeId": seed_employee_id,
            "detailedAddress": "测试地址",
        })
        body = resp.json()
        assert body.get("code") == _ADD_OK and body.get("data"), (
            f"造土地失败：{resp.text[:300]}"
        )
        sandbox = OrderSandbox(
            kind="land",
            target_id=body["data"]["id"],
            initial={"status": status},
            customer=customer,
            admin=admin,
            name=name,
            db=mysql_conn,
        )
        sandboxes.append(sandbox)
        return sandbox

    yield _make

    for sandbox in reversed(sandboxes):
        sandbox.rollback()

