CREATE TABLE IF NOT EXISTS chat_quota (
    _openid CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    period CHAR(7) NOT NULL,
    used INT NOT NULL DEFAULT 0,
    limit_ INT NOT NULL DEFAULT 5,
    updatedAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    PRIMARY KEY chat_quota_openid_period (_openid, period)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COMMENT='聊天免费额度表';
