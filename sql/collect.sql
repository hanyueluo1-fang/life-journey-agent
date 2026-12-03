CREATE TABLE IF NOT EXISTS collect (
    article_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_url TEXT NOT NULL,
    title TEXT NOT NULL,
    publish_time DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    body LONGTEXT NOT NULL,
    images JSON NOT NULL,
    event_source_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
    PRIMARY KEY (article_id),
    KEY collect_publish_time (publish_time)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4;
