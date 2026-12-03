-- 建库脚本。执行前把 ${DB_PASSWORD} 换成随机强口令（与部署文档第 3 步输入的一致），
-- 口令只写进服务器 .env（权限 600），不要提交真实值到仓库。
CREATE DATABASE IF NOT EXISTS life_agent CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'life_agent'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON life_agent.* TO 'life_agent'@'localhost';
FLUSH PRIVILEGES;
SELECT user,host FROM mysql.user WHERE user='life_agent';
