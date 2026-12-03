CREATE TABLE IF NOT EXISTS chat_api_key (
    _openid CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    provider VARCHAR(32) NOT NULL,
    cipher TEXT NOT NULL,
    createdAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    updatedAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    PRIMARY KEY chat_api_key_openid (_openid)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COMMENT='聊天用户 API Key 加密存储表';
