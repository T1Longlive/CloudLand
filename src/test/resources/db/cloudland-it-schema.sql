-- ======================================================================
-- 集成测试专用 schema（Testcontainers MySQL 8 启动时执行）
-- ----------------------------------------------------------------------
-- 只保留下单链路真正用到的表，DDL 与仓库根目录 cloudland.sql 对齐：
--   land_type → user → land → cloudland_file
--   user → product
--   user → order2
--
-- 为什么不直接灌 cloudland.sql：
--   那份 dump 带大量演示数据和外键依赖，测试只需要结构 + 自己造数；
--   但表/列/索引必须与生产一致，否则 MyBatis 映射与真实 SQL 的验证会失真。
--   生产 DDL 变更时，这个文件必须同步 —— 它是测试对 schema 的显式契约。
-- ======================================================================

DROP TABLE IF EXISTS `order2`;
DROP TABLE IF EXISTS `cloudland_file`;
DROP TABLE IF EXISTS `product`;
DROP TABLE IF EXISTS `land`;
DROP TABLE IF EXISTS `user`;
DROP TABLE IF EXISTS `land_type`;

CREATE TABLE `land_type` (
  `id` int(11) NOT NULL,
  `name` varchar(20) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL DEFAULT '测试数据',
  `description` varchar(255) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL DEFAULT '无',
  PRIMARY KEY (`id`) USING BTREE
) ENGINE = InnoDB DEFAULT CHARSET = utf8 COLLATE = utf8_bin ROW_FORMAT = DYNAMIC;

CREATE TABLE `user` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `username` varchar(20) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL DEFAULT '0',
  `password` varchar(100) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  `age` int(11) NOT NULL,
  `phone` char(11) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  `address` varchar(25) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  `img` varchar(100) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL DEFAULT 'basic.png',
  `power` int(1) NOT NULL DEFAULT 0,
  `debt` double(10, 2) NOT NULL DEFAULT 0.00,
  `detailed_address` varchar(255) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  `status` int(1) NOT NULL DEFAULT 1,
  `mail` varchar(255) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  PRIMARY KEY (`id`) USING BTREE,
  UNIQUE KEY `uk_user_phone` (`phone`) USING BTREE,
  UNIQUE KEY `uk_user_mail` (`mail`) USING BTREE
) ENGINE = InnoDB AUTO_INCREMENT = 100 DEFAULT CHARSET = utf8 COLLATE = utf8_bin ROW_FORMAT = DYNAMIC;

CREATE TABLE `land` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `land_name` varchar(25) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL DEFAULT '测试数据',
  `land_type` int(10) NOT NULL DEFAULT 1,
  `description` varchar(500) CHARACTER SET utf8 COLLATE utf8_german2_ci NOT NULL DEFAULT '无',
  `address` varchar(50) CHARACTER SET utf8 COLLATE utf8_bin NOT NULL,
  `ordered` int(5) NOT NULL DEFAULT 100,
  `price` double(10, 2) NOT NULL DEFAULT 0.00,
  `a_id` int(10) NOT NULL,
  `status` int(5) NOT NULL DEFAULT 0,
  `area` double(25, 2) NOT NULL DEFAULT 0.00,
  `employee_id` int(11) NULL DEFAULT NULL,
  `detailed_address` varchar(255) CHARACTER SET utf8 COLLATE utf8_bin NULL DEFAULT NULL,
  PRIMARY KEY (`id`) USING BTREE,
  CONSTRAINT `fk_land_land_type` FOREIGN KEY (`land_type`) REFERENCES `land_type` (`id`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_land_employee` FOREIGN KEY (`employee_id`) REFERENCES `user` (`id`) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT `fk_land_upload_user` FOREIGN KEY (`a_id`) REFERENCES `user` (`id`) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE = InnoDB AUTO_INCREMENT = 1000 DEFAULT CHARSET = utf8 COLLATE = utf8_bin ROW_FORMAT = DYNAMIC;

CREATE TABLE `cloudland_file` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `path` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  `land_id` int(11) NOT NULL,
  `type` int(1) NOT NULL,
  PRIMARY KEY (`id`) USING BTREE,
  KEY `idx_cloudland_file_land_id` (`land_id`) USING BTREE,
  CONSTRAINT `fk_cloudland_file_land` FOREIGN KEY (`land_id`) REFERENCES `land` (`id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB AUTO_INCREMENT = 1000 DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_bin ROW_FORMAT = Dynamic;

CREATE TABLE `product` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `product_name` varchar(25) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  `description` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  `ordered` int(255) NOT NULL,
  `price` double(10, 2) NOT NULL,
  `status` int(1) NOT NULL DEFAULT 0,
  `a_id` int(10) NOT NULL DEFAULT 1,
  `num` double(10, 2) NOT NULL,
  `img` varchar(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
  PRIMARY KEY (`id`) USING BTREE,
  KEY `idx_product_a_id` (`a_id`) USING BTREE,
  CONSTRAINT `fk_product_user` FOREIGN KEY (`a_id`) REFERENCES `user` (`id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB AUTO_INCREMENT = 1000 DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_bin ROW_FORMAT = Dynamic;

CREATE TABLE `order2` (
  `id` int(11) NOT NULL AUTO_INCREMENT,
  `p_id` int(11) NULL DEFAULT NULL,
  `num` int(11) NULL DEFAULT NULL,
  `u_id` int(11) NULL DEFAULT NULL,
  `create_time` datetime NULL DEFAULT NULL,
  `pay_time` datetime NULL DEFAULT NULL,
  `status` int(11) NULL DEFAULT NULL,
  `del` int(11) NULL DEFAULT NULL,
  PRIMARY KEY (`id`) USING BTREE,
  KEY `idx_order2_u_id` (`u_id`) USING BTREE,
  CONSTRAINT `fk_order2_user` FOREIGN KEY (`u_id`) REFERENCES `user` (`id`) ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB AUTO_INCREMENT = 1000 DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_bin ROW_FORMAT = Dynamic;

-- 集成测试固定夹具：一个可租土地类型 + 一个客户 + 一个员工。
-- 具体业务数据由用例自己造、自己清，避免用例之间互相污染。
INSERT INTO `land_type` (`id`, `name`, `description`) VALUES (1, '农用地', '集成测试夹具');
INSERT INTO `user` (`id`, `username`, `password`, `age`, `phone`, `address`, `img`, `power`, `debt`, `detailed_address`, `status`, `mail`)
VALUES (1, '测试员工', 'x', 20, '19900000001', '110000,110100,110101', 'basic.png', 1, 0.00, '测试地址', 1, 'it-staff@example.com');
INSERT INTO `user` (`id`, `username`, `password`, `age`, `phone`, `address`, `img`, `power`, `debt`, `detailed_address`, `status`, `mail`)
VALUES (5, '测试客户', 'x', 20, '19900000005', '110000,110100,110101', 'basic.png', 0, 0.00, '测试地址', 1, 'it-customer@example.com');
INSERT INTO `user` (`id`, `username`, `password`, `age`, `phone`, `address`, `img`, `power`, `debt`, `detailed_address`, `status`, `mail`)
VALUES (6, '其他客户', 'x', 20, '19900000006', '110000,110100,110101', 'basic.png', 0, 0.00, '测试地址', 1, 'it-other@example.com');
