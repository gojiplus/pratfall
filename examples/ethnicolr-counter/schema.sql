CREATE TABLE IF NOT EXISTS counts (
    day_utc TEXT NOT NULL,
    version TEXT NOT NULL,
    operation TEXT NOT NULL,
    error TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    reports INTEGER NOT NULL,
    PRIMARY KEY (day_utc, version, operation, error, fingerprint)
);
