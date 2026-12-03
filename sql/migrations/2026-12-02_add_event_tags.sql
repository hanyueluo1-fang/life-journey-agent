-- 为公众号事件增加分类标签列。
-- CREATE TABLE IF NOT EXISTS 不会修改旧表，历史库需单独执行本迁移。
ALTER TABLE collect_event ADD COLUMN tags JSON NULL AFTER evidence;
