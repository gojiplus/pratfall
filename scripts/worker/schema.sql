CREATE TABLE IF NOT EXISTS counts (
    day_utc TEXT NOT NULL,
    version TEXT NOT NULL,
    operation TEXT NOT NULL,
    error TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    reports INTEGER NOT NULL,
    PRIMARY KEY (day_utc, version, operation, error, fingerprint)
);
CREATE TABLE IF NOT EXISTS daily (
    day_utc TEXT PRIMARY KEY,
    accepted INTEGER NOT NULL
);
-- Count new and recurring failures against the same atomic daily budget.
CREATE TRIGGER IF NOT EXISTS new_failure AFTER INSERT ON counts
BEGIN
    INSERT INTO daily VALUES (NEW.day_utc, 1)
    ON CONFLICT(day_utc) DO UPDATE SET accepted = accepted + 1;
END;
CREATE TRIGGER IF NOT EXISTS recurring_failure AFTER UPDATE ON counts
BEGIN
    UPDATE daily SET accepted = accepted + 1 WHERE day_utc = NEW.day_utc;
END;
