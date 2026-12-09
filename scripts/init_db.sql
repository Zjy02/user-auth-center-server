-- =============================================================================
-- 本地开发数据库初始化（用 root 执行一次即可，可重复执行）
--
--   mysql -u root -p < scripts/init_db.sql
--
-- 做了什么：
--   1. 建两个库：auth_center（业务）、auth_center_test（自动化测试专用）
--      为什么要分开？测试会清表/回滚，混用业务库迟早把开发数据清掉。
--   2. 建一个专用账号 auth_app，只授权这两个库（最小权限原则）。
--      不用 root 连应用：应用被攻破时，损失范围被限制在这两个库内。
--
-- ⚠️ 上线前必须把下面的口令改掉，并同步修改 .env 的 DATABASE_URL。
--    （生产环境配置校验会拦截占位口令，服务直接起不来）
--
-- 关于口令：MySQL 8/9 默认启用 validate_password 组件，要求"长度≥8 + 大小写 + 数字 + 特殊字符"。
-- 所以 'change_me_123' 这种写法会被拒绝（ERROR 1819）。
-- 这里用 Auth_12345678：下划线算特殊字符，且不会破坏 URL 形式的 DSN 解析
-- （@ : / # 等字符出现在密码里时必须百分号编码，很麻烦，开发环境刻意避开）。
-- =============================================================================

CREATE DATABASE IF NOT EXISTS `auth_center`
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE DATABASE IF NOT EXISTS `auth_center_test`
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

-- 'localhost' 与 '127.0.0.1' 在 MySQL 里是两个不同的 host 匹配项，
-- 应用用 127.0.0.1 连接，所以两个都建，避免"本机能连、换台机器报 Access denied"。
CREATE USER IF NOT EXISTS 'auth_app'@'localhost' IDENTIFIED BY 'Auth_12345678';
CREATE USER IF NOT EXISTS 'auth_app'@'127.0.0.1' IDENTIFIED BY 'Auth_12345678';

GRANT ALL PRIVILEGES ON `auth_center`.* TO 'auth_app'@'localhost';
GRANT ALL PRIVILEGES ON `auth_center`.* TO 'auth_app'@'127.0.0.1';
GRANT ALL PRIVILEGES ON `auth_center_test`.* TO 'auth_app'@'localhost';
GRANT ALL PRIVILEGES ON `auth_center_test`.* TO 'auth_app'@'127.0.0.1';

FLUSH PRIVILEGES;

-- 自检：以下两条应能查到 2 个库与 1 个用户
-- SHOW DATABASES LIKE 'auth_center%';
-- SELECT user, host FROM mysql.user WHERE user = 'auth_app';
