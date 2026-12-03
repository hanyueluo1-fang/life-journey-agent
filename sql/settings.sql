CREATE TABLE IF NOT EXISTS settings (
    _openid CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    lastPeriodStart VARCHAR(10) NOT NULL DEFAULT '',
    avgCycleDays SMALLINT NOT NULL DEFAULT 29,
    avgPeriodDays SMALLINT NOT NULL DEFAULT 6,
    remindBeforeDays SMALLINT NOT NULL DEFAULT 2,
    reminderTime VARCHAR(5) NOT NULL DEFAULT '21:00',
    silentMode TINYINT(1) NOT NULL DEFAULT 1,
    quietStart VARCHAR(5) NOT NULL DEFAULT '22:30',
    quietEnd VARCHAR(5) NOT NULL DEFAULT '07:30',
    sportsPreference JSON NOT NULL DEFAULT ('["run", "yoga", "swim", "walk"]'),
    createdAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    updatedAt DATETIME(6) NOT NULL COMMENT 'Asia/Shanghai',
    UNIQUE KEY settings_openid (_openid)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4;
