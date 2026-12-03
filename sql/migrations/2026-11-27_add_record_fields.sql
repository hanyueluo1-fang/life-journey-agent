-- 为已存在的 records 表补充小程序实际读写字段。
-- CREATE TABLE IF NOT EXISTS 不会修改旧表，历史库必须单独执行本迁移。
ALTER TABLE records
    ADD COLUMN note VARCHAR(512) NULL AFTER symptoms,
    ADD COLUMN flowLevel VARCHAR(8) NULL AFTER note,
    ADD COLUMN pain VARCHAR(8) NULL AFTER flowLevel,
    ADD COLUMN temperature VARCHAR(8) NULL AFTER pain,
    ADD COLUMN mood VARCHAR(16) NULL AFTER temperature,
    ADD COLUMN moodLabel VARCHAR(16) NULL AFTER mood;
