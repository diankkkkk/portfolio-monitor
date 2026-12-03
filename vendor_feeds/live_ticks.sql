-- Lakebase serving schema for the live vendor tick stream (project ironshore-vendor-feeds-live, db databricks_postgres).
-- live_feed_job.py upserts into live.ticks (a 20,000-slot ring buffer keyed on slot = seq mod 20,000).
-- Triggers stamp ingest time and maintain the latest quote per (security, source) plus a breach log.
-- Three clocks per row: asof_ts (when the price is as of: trade execution, evaluation or snapshot time),
-- event_ts (when the source published it) and ingested_at (Lakebase commit).
-- Apply: PGPASSWORD=<token> psql "host=<host> user=<you> dbname=databricks_postgres sslmode=require" -f live_ticks.sql

CREATE SCHEMA IF NOT EXISTS live;

CREATE TABLE IF NOT EXISTS live.ticks (
  slot          BIGINT PRIMARY KEY,
  seq           BIGINT NOT NULL,
  event_ts      TIMESTAMPTZ NOT NULL,
  security_id   TEXT NOT NULL,
  vendor        TEXT NOT NULL,
  vendor_rank   INT NOT NULL,
  display_ticker TEXT,
  liq_class     TEXT,
  price         DOUBLE PRECISION NOT NULL,
  eod_price     DOUBLE PRECISION,
  consensus     DOUBLE PRECISION,
  tolerance     DOUBLE PRECISION,
  rate_bp       DOUBLE PRECISION,
  spread_bp     DOUBLE PRECISION,
  breach        BOOLEAN NOT NULL,
  ingested_at   TIMESTAMPTZ
);
ALTER TABLE live.ticks ADD COLUMN IF NOT EXISTS asof_ts TIMESTAMPTZ;
ALTER TABLE live.ticks ADD COLUMN IF NOT EXISTS trade_size DOUBLE PRECISION;
ALTER TABLE live.ticks ADD COLUMN IF NOT EXISTS side TEXT;
ALTER TABLE live.ticks ADD COLUMN IF NOT EXISTS odd_lot BOOLEAN;
CREATE INDEX IF NOT EXISTS ticks_ingested_idx ON live.ticks (ingested_at DESC);
CREATE INDEX IF NOT EXISTS ticks_seq_idx ON live.ticks (seq);

CREATE TABLE IF NOT EXISTS live.quotes (
  security_id   TEXT NOT NULL,
  vendor        TEXT NOT NULL,
  vendor_rank   INT NOT NULL,
  display_ticker TEXT,
  liq_class     TEXT,
  price         DOUBLE PRECISION NOT NULL,
  prev_price    DOUBLE PRECISION,
  eod_price     DOUBLE PRECISION,
  consensus     DOUBLE PRECISION,
  tolerance     DOUBLE PRECISION,
  breach        BOOLEAN NOT NULL,
  n_ticks       BIGINT NOT NULL DEFAULT 1,
  event_ts      TIMESTAMPTZ NOT NULL,
  ingested_at   TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (security_id, vendor)
);
ALTER TABLE live.quotes ADD COLUMN IF NOT EXISTS asof_ts TIMESTAMPTZ;
ALTER TABLE live.quotes ADD COLUMN IF NOT EXISTS trade_size DOUBLE PRECISION;
ALTER TABLE live.quotes ADD COLUMN IF NOT EXISTS side TEXT;
ALTER TABLE live.quotes ADD COLUMN IF NOT EXISTS odd_lot BOOLEAN;

CREATE TABLE IF NOT EXISTS live.breaches (
  id            BIGSERIAL PRIMARY KEY,
  seq           BIGINT NOT NULL,
  event_ts      TIMESTAMPTZ NOT NULL,
  ingested_at   TIMESTAMPTZ NOT NULL,
  security_id   TEXT NOT NULL,
  vendor        TEXT NOT NULL,
  display_ticker TEXT,
  price         DOUBLE PRECISION NOT NULL,
  consensus     DOUBLE PRECISION,
  tolerance     DOUBLE PRECISION
);
ALTER TABLE live.breaches ADD COLUMN IF NOT EXISTS asof_ts TIMESTAMPTZ;
ALTER TABLE live.breaches ADD COLUMN IF NOT EXISTS trade_size DOUBLE PRECISION;
CREATE INDEX IF NOT EXISTS breaches_ts_idx ON live.breaches (ingested_at DESC);

CREATE OR REPLACE FUNCTION live.stamp_tick() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.ingested_at := clock_timestamp();
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION live.fan_out_tick() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  was_breach BOOLEAN;
BEGIN
  SELECT breach INTO was_breach FROM live.quotes WHERE security_id = NEW.security_id AND vendor = NEW.vendor;
  INSERT INTO live.quotes AS q (security_id, vendor, vendor_rank, display_ticker, liq_class, price, prev_price, eod_price,
                                consensus, tolerance, breach, event_ts, ingested_at, asof_ts, trade_size, side, odd_lot)
  VALUES (NEW.security_id, NEW.vendor, NEW.vendor_rank, NEW.display_ticker, NEW.liq_class, NEW.price, NULL, NEW.eod_price,
          NEW.consensus, NEW.tolerance, NEW.breach, NEW.event_ts, NEW.ingested_at, NEW.asof_ts, NEW.trade_size, NEW.side, NEW.odd_lot)
  ON CONFLICT (security_id, vendor) DO UPDATE
    SET prev_price = q.price, price = EXCLUDED.price, breach = EXCLUDED.breach, n_ticks = q.n_ticks + 1,
        event_ts = EXCLUDED.event_ts, ingested_at = EXCLUDED.ingested_at, asof_ts = EXCLUDED.asof_ts,
        trade_size = EXCLUDED.trade_size, side = EXCLUDED.side, odd_lot = EXCLUDED.odd_lot,
        eod_price = EXCLUDED.eod_price, consensus = EXCLUDED.consensus, tolerance = EXCLUDED.tolerance
    WHERE EXCLUDED.event_ts >= q.event_ts;
  -- log a breach only when a quote line moves out of tolerance, not on every tick while it stays out
  IF NEW.breach AND NOT COALESCE(was_breach, FALSE) THEN
    INSERT INTO live.breaches (seq, event_ts, ingested_at, security_id, vendor, display_ticker, price, consensus, tolerance, asof_ts, trade_size)
    VALUES (NEW.seq, NEW.event_ts, NEW.ingested_at, NEW.security_id, NEW.vendor, NEW.display_ticker, NEW.price, NEW.consensus, NEW.tolerance,
            NEW.asof_ts, NEW.trade_size);
  END IF;
  RETURN NULL;
END $$;

DROP TRIGGER IF EXISTS ticks_stamp ON live.ticks;
CREATE TRIGGER ticks_stamp BEFORE INSERT OR UPDATE ON live.ticks FOR EACH ROW EXECUTE FUNCTION live.stamp_tick();
DROP TRIGGER IF EXISTS ticks_fan_out ON live.ticks;
CREATE TRIGGER ticks_fan_out AFTER INSERT OR UPDATE ON live.ticks FOR EACH ROW EXECUTE FUNCTION live.fan_out_tick();

-- Indicative intraday mark: walk the evaluated sources (ICE CEP, BVAL snapshot) in hierarchy order, skipping
-- quotes that breach tolerance. TRACE prints and market factors are evidence, not marks. Not the price of record.
DROP VIEW IF EXISTS live.golden;
CREATE VIEW live.golden AS
SELECT DISTINCT ON (security_id)
       security_id, display_ticker, vendor AS golden_source, price AS golden_price, eod_price, consensus, tolerance,
       breach, asof_ts, ingested_at
FROM live.quotes
WHERE vendor IN ('ICE', 'BVAL', 'EXCH')
ORDER BY security_id, breach, vendor_rank;

-- Rows from the old one-tick-per-vendor model (LSEG, PricingDirect, loans) are not intraday sources.
DELETE FROM live.quotes WHERE vendor NOT IN ('MKT', 'EXCH', 'ICE', 'TRACE', 'BVAL') OR asof_ts IS NULL;
DELETE FROM live.breaches WHERE asof_ts IS NULL;

-- App service principal: the role is created when the postgres resource is attached to the app.
-- setup/live_stream.py replaces :app_sp with the app's service principal client id.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = ':app_sp') THEN
    EXECUTE 'GRANT USAGE ON SCHEMA live TO ":app_sp"';
    EXECUTE 'GRANT SELECT ON ALL TABLES IN SCHEMA live TO ":app_sp"';
    EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA live GRANT SELECT ON TABLES TO ":app_sp"';
  END IF;
END $$;
