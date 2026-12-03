CREATE TABLE IF NOT EXISTS chat_log (
    id BIGINT NOT NULL AUTO_INCREMENT,
    _openid CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    source VARCHAR(128) NULL,
    accountType VARCHAR(16) NOT NULL,
    tokens INT NULL,
    createdAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    PRIMARY KEY chat_log_id (id),
    KEY chat_log_openid_created (_openid, createdAt)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COMMENT='聊天调用日志表';
