package com.cloudland.integration;

import com.alipay.api.AlipayClient;
import com.cloudland.Interceptor.MyInterceptor;
import com.cloudland.controller.result.Code;
import com.cloudland.controller.result.Result;
import com.cloudland.pojo.Order2;
import com.cloudland.pojo.User;
import com.cloudland.pojo.vo.OrderVO;
import com.cloudland.service.IOrder2Service;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.mock.mockito.MockBean;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.TestPropertySource;
import org.springframework.web.context.request.RequestContextHolder;
import org.springframework.web.context.request.ServletRequestAttributes;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.MySQLContainer;
import org.testcontainers.utility.DockerImageName;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * 下单链路的服务集成测试：真实 MySQL 8 + Redis 7，不 mock Mapper。
 *
 * <p>为什么需要这一层：
 * 单元测试用 Mockito 验证「调用了哪条 SQL」，但它证明不了「这条 SQL 在真实数据库里
 * 真的能防住并发」；接口测试又依赖一个外部启动的后端进程，无法在单元作业里跑。
 * 这一层补上中间缺口：Spring 容器 + MyBatis + 真实事务 + 真实行锁。
 *
 * <p>覆盖的场景：
 * <ul>
 *   <li>产品下单扣库存、库存不足不落单；</li>
 *   <li>并发下单不超卖、不丢失更新（条件 UPDATE 的真实行为）；</li>
 *   <li>删未支付订单回补库存、删已支付订单只软删；</li>
 *   <li>土地订单原子锁地 / 删单释放；</li>
 *   <li>支付回调写 Redis 映射 → 订单置已支付（真实 Redis）。</li>
 * </ul>
 *
 * <p>命名以 IT 结尾，由 maven-failsafe-plugin 在 {@code mvn verify} 阶段执行；
 * {@code mvn test} 与镜像构建不会启动 Docker。CI 的 integration 作业负责跑它。
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.MOCK)
@TestPropertySource(properties = {
        "mybatis-plus.configuration.log-impl=org.apache.ibatis.logging.nologging.NoLoggingImpl",
        "spring.mail.host=127.0.0.1",
        "spring.mail.port=2525",
        "code.master-enabled=true",
        "code.master-value=000000"
})
class OrderFlowIT {

    private static final String REDIS_PASSWORD = "it-password";

    private static final MySQLContainer<?> MYSQL =
            new MySQLContainer<>(DockerImageName.parse("mysql:8.0"))
                    .withDatabaseName("cloudland_it")
                    .withUsername("test")
                    .withPassword("test")
                    // schema 与生产 cloudland.sql 对齐，见文件头说明
                    .withInitScript("db/cloudland-it-schema.sql");

    private static final GenericContainer<?> REDIS =
            new GenericContainer<>(DockerImageName.parse("redis:7-alpine"))
                    .withExposedPorts(6379)
                    .withCommand("redis-server", "--requirepass", REDIS_PASSWORD);

    static {
        MYSQL.start();
        REDIS.start();
    }

    @DynamicPropertySource
    static void registerProperties(DynamicPropertyRegistry registry) {
        registry.add("spring.datasource.url", MYSQL::getJdbcUrl);
        registry.add("spring.datasource.username", MYSQL::getUsername);
        registry.add("spring.datasource.password", MYSQL::getPassword);
        registry.add("spring.redis.host", REDIS::getHost);
        registry.add("spring.redis.port", () -> REDIS.getMappedPort(6379));
        registry.add("spring.redis.password", () -> REDIS_PASSWORD);
        registry.add("access-file.location",
                () -> System.getProperty("java.io.tmpdir") + "/cloudland-it-files");
    }

    @Autowired
    private IOrder2Service orderService;
    @Autowired
    private JdbcTemplate jdbc;
    @Autowired
    private StringRedisTemplate redis;

    /** 支付宝客户端只在下单链路之外使用；测试里替换掉，避免依赖真实密钥。 */
    @MockBean
    private AlipayClient alipayClient;

    @BeforeEach
    void cleanBusinessData() {
        // 只清业务数据；user / land_type 是 schema 里的固定夹具
        jdbc.update("DELETE FROM order2");
        jdbc.update("DELETE FROM cloudland_file");
        jdbc.update("DELETE FROM product");
        jdbc.update("DELETE FROM land");
    }

    @AfterEach
    void clearRequestContext() {
        RequestContextHolder.resetRequestAttributes();
    }

    // ==================== 产品下单 ====================

    @Test
    @DisplayName("产品下单：库存被真实扣减，订单按当前登录用户落库")
    void productOrderDeductsStockAndPersistsOrder() {
        int pid = createProduct(10);

        Result result = addOrderAs(5, 0, pid, 3);

        assertThat(result.getCode()).isEqualTo(Code.ADD_OK);
        assertThat(stockOf(pid)).isEqualTo(7.0);
        assertThat(countOrders()).isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT u_id FROM order2 WHERE p_id = ?", Integer.class, pid))
                .isEqualTo(5);
        assertThat(jdbc.queryForObject("SELECT status FROM order2 WHERE p_id = ?", Integer.class, pid))
                .isEqualTo(0);
    }

    @Test
    @DisplayName("库存不足：拒绝下单且不产生订单、不扣库存")
    void insufficientStockIsRejectedWithoutSideEffects() {
        int pid = createProduct(1);

        Result result = addOrderAs(5, 0, pid, 2);

        assertThat(result.getCode()).isEqualTo(Code.ADD_ERR);
        assertThat(stockOf(pid)).isEqualTo(1.0);
        assertThat(countOrders()).isZero();
    }

    @Test
    @DisplayName("并发 10 路抢 1 件库存：只能成功 1 单，库存归零")
    void concurrentOrdersNeverOversell() throws Exception {
        int pid = createProduct(1);

        List<Result> results = fireConcurrent(10, () -> addOrderInThread(5, 0, pid, 1));

        assertThat(countOk(results)).isEqualTo(1);
        assertThat(stockOf(pid)).isZero();
        assertThat(countOrders()).isEqualTo(1);
    }

    @Test
    @DisplayName("库存充足时 8 路并发下单：全部成交且库存精确扣减 8")
    void concurrentOrdersDoNotLoseStockUpdates() throws Exception {
        int pid = createProduct(20);

        List<Result> results = fireConcurrent(8, () -> addOrderInThread(5, 0, pid, 1));

        assertThat(countOk(results)).isEqualTo(8);
        assertThat(stockOf(pid)).isEqualTo(12.0);
        assertThat(countOrders()).isEqualTo(8);
    }

    // ==================== 删单回补 ====================

    @Test
    @DisplayName("删除未支付产品订单：库存原子回补，订单被物理删除")
    void deletingUnpaidOrderRestoresStock() {
        int pid = createProduct(10);
        addOrderAs(5, 0, pid, 3);
        int orderId = onlyOrderId();

        Result result = deleteOrderAs(5, 0, orderId);

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        assertThat(stockOf(pid)).isEqualTo(10.0);
        assertThat(countOrders()).isZero();
    }

    @Test
    @DisplayName("删除已支付订单：只软删，不回补库存")
    void deletingPaidOrderOnlySoftDeletes() {
        int pid = createProduct(10);
        addOrderAs(5, 0, pid, 3);
        int orderId = onlyOrderId();
        jdbc.update("UPDATE order2 SET status = 1, pay_time = NOW() WHERE id = ?", orderId);

        Result result = deleteOrderAs(5, 0, orderId);

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        assertThat(stockOf(pid)).isEqualTo(7.0);
        assertThat(jdbc.queryForObject("SELECT del FROM order2 WHERE id = ?", Integer.class, orderId))
                .isEqualTo(1);
    }

    @Test
    @DisplayName("产品已被删除的历史订单：删单仍成功，不因空指针卡死")
    void deletingOrderForMissingProductStillSucceeds() {
        int orderId = insertOrder(999, 2, 5, 0);

        Result result = deleteOrderAs(5, 0, orderId);

        assertThat(result.getCode()).isEqualTo(Code.DELETE_OK);
        assertThat(countOrders()).isZero();
    }

    // ==================== 土地锁地 ====================

    @Test
    @DisplayName("土地下单：条件更新把 status 1→0；删单后释放回 1")
    void landOrderLocksAndReleasesLand() {
        int landId = createLand();

        Result added = addOrderAs(5, 0, landId, -1);
        assertThat(added.getCode()).isEqualTo(Code.ADD_OK);
        assertThat(landStatusOf(landId)).isZero();

        Result deleted = deleteOrderAs(5, 0, onlyOrderId());
        assertThat(deleted.getCode()).isEqualTo(Code.DELETE_OK);
        assertThat(landStatusOf(landId)).isEqualTo(1);
    }

    @Test
    @DisplayName("两个客户并发租同一块地：恰好一成一败")
    void concurrentRentOnlyOneWins() throws Exception {
        int landId = createLand();

        List<Result> results = fireConcurrent(2, () -> addOrderInThread(5, 0, landId, -1));

        assertThat(countOk(results)).isEqualTo(1);
        assertThat(landStatusOf(landId)).isZero();
        assertThat(countOrders()).isEqualTo(1);
    }

    // ==================== 支付回调 / 查询归属 ====================

    @Test
    @DisplayName("支付回调：Redis 交易映射 → 订单置已支付并写 payTime，映射被删除")
    void payCallbackMarksOrderPaidAndDeletesMapping() {
        int orderId = insertOrder(1, 2, 5, 0);
        bindRequest(5, 0);
        orderService.saveTradeMapping("IT-TRADE-NO", new Integer[]{orderId});

        orderService.handlePaySuccess("IT-TRADE-NO");

        assertThat(jdbc.queryForObject("SELECT status FROM order2 WHERE id = ?", Integer.class, orderId))
                .isEqualTo(1);
        assertThat(jdbc.queryForObject("SELECT pay_time FROM order2 WHERE id = ?", Object.class, orderId))
                .isNotNull();
        assertThat(redis.hasKey("alipay:trade:IT-TRADE-NO")).isFalse();
    }

    @Test
    @DisplayName("订单查询：客户只能看到自己的订单，即使请求体传了别人的 id")
    void customerCanOnlySeeOwnOrders() {
        int pid = createProduct(10);
        insertOrder(pid, 2, 5, 0);
        insertOrder(pid, 1, 6, 0);
        bindRequest(5, 0);

        Result result = orderService.selectOrder(new User().setId(6));

        assertThat(result.getCode()).isEqualTo(Code.SELECT_OK);
        @SuppressWarnings("unchecked")
        List<OrderVO> orders = (List<OrderVO>) result.getData();
        assertThat(orders).hasSize(1);
        assertThat(orders.get(0).getUId()).isEqualTo(5);
    }

    // ==================== 夹具与工具 ====================

    private int createProduct(double stock) {
        String name = "IT-" + UUID.randomUUID().toString().substring(0, 8);
        jdbc.update("INSERT INTO product(product_name, description, ordered, price, status, a_id, num, img) "
                        + "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                name, "集成测试造数", 0, 10.0, 1, 5, stock, "");
        return jdbc.queryForObject("SELECT id FROM product WHERE product_name = ?", Integer.class, name);
    }

    private int createLand() {
        String name = "IT-LAND-" + UUID.randomUUID().toString().substring(0, 8);
        jdbc.update("INSERT INTO land(land_name, land_type, description, address, ordered, price, a_id, status, area, employee_id, detailed_address) "
                        + "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                name, 1, "集成测试造数", "110000,110100,110101", 0, 100.0, 5, 1, 100.0, 1, "测试地址");
        return jdbc.queryForObject("SELECT id FROM land WHERE land_name = ?", Integer.class, name);
    }

    private int insertOrder(int pId, int num, int uId, int status) {
        jdbc.update("INSERT INTO order2(p_id, num, u_id, create_time, status, del) VALUES (?, ?, ?, NOW(), ?, 0)",
                pId, num, uId, status);
        return jdbc.queryForObject("SELECT id FROM order2 ORDER BY id DESC LIMIT 1", Integer.class);
    }

    private int onlyOrderId() {
        return jdbc.queryForObject("SELECT id FROM order2", Integer.class);
    }

    private double stockOf(int pid) {
        return jdbc.queryForObject("SELECT num FROM product WHERE id = ?", Double.class, pid);
    }

    private int landStatusOf(int landId) {
        return jdbc.queryForObject("SELECT status FROM land WHERE id = ?", Integer.class, landId);
    }

    private int countOrders() {
        return jdbc.queryForObject("SELECT COUNT(*) FROM order2", Integer.class);
    }

    private long countOk(List<Result> results) {
        return results.stream().filter(r -> Code.ADD_OK.equals(r.getCode())).count();
    }

    private void bindRequest(int userId, int power) {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setAttribute(MyInterceptor.ATTR_USER_ID, userId);
        request.setAttribute(MyInterceptor.ATTR_USER_POWER, power);
        RequestContextHolder.setRequestAttributes(new ServletRequestAttributes(request));
    }

    private Result addOrderAs(int userId, int power, int pId, int num) {
        bindRequest(userId, power);
        return orderService.addOrder(new Order2().setPId(pId).setNum(num).setUId(userId));
    }

    /** 并发线程必须各自绑定请求上下文：RequestContextHolder 是 ThreadLocal。 */
    private Result addOrderInThread(int userId, int power, int pId, int num) {
        bindRequest(userId, power);
        try {
            return orderService.addOrder(new Order2().setPId(pId).setNum(num).setUId(userId));
        } finally {
            RequestContextHolder.resetRequestAttributes();
        }
    }

    private Result deleteOrderAs(int userId, int power, int orderId) {
        bindRequest(userId, power);
        return orderService.deleteOrder(orderId);
    }

    private List<Result> fireConcurrent(int threads, ThrowingSupplier<Result> task) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(threads);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Result>> futures = new ArrayList<>();
        try {
            for (int i = 0; i < threads; i++) {
                futures.add(pool.submit(() -> {
                    start.await();
                    return task.get();
                }));
            }
            start.countDown();
            List<Result> results = new ArrayList<>();
            for (Future<Result> future : futures) {
                results.add(future.get(30, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    @FunctionalInterface
    private interface ThrowingSupplier<T> {
        T get() throws Exception;
    }
}
