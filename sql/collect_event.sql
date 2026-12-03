CREATE TABLE IF NOT EXISTS collect_event (
    event_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    article_id CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    event_date DATE NOT NULL,
    event_text TEXT NOT NULL,
    evidence TEXT NOT NULL,
    tags JSON NULL,
    PRIMARY KEY (event_id),
    KEY collect_event_date (event_date),
    KEY collect_event_article (article_id),
    CONSTRAINT collect_event_article_fk FOREIGN KEY (article_id)
        REFERENCES collect (article_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4;
