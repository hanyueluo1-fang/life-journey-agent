CREATE TABLE IF NOT EXISTS users (
    _openid CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    nickName VARCHAR(64) NOT NULL,
    avatarUrl VARCHAR(512) NOT NULL,
    createdAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    updatedAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    UNIQUE KEY users_openid (_openid)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4;
