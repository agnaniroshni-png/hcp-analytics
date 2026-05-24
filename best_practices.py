import os
"""
Best Practices Implementation for pharma_analytics.db
  1. Read-only service account (simulated via a restricted connection wrapper)
  2. Pre-aggregated views (7 views covering common query patterns)
  3. Row-level security (territory-scoped query enforcement)
"""

import sqlite3
import json
from datetime import date

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pharma_analytics.db")

# ══════════════════════════════════════════════════════════════════════════
#  1. PRE-AGGREGATED VIEWS
#     SQLite supports CREATE VIEW — these behave identically to Snowflake views
# ══════════════════════════════════════════════════════════════════════════

VIEWS = {

    # Monthly HCP reach rollup per territory
    "VW_HCP_REACH_MONTHLY": """
        CREATE VIEW IF NOT EXISTS VW_HCP_REACH_MONTHLY AS
        SELECT
            territory,
            specialty,
            strftime('%Y-%m', call_date)          AS month,
            call_type,
            COUNT(*)                               AS total_calls,
            SUM(reach_flag)                        AS completed_calls,
            COUNT(DISTINCT npi)                    AS unique_hcps_called,
            ROUND(AVG(reach_flag) * 100, 1)        AS reach_rate_pct
        FROM HCP_REACH
        GROUP BY territory, specialty, month, call_type
    """,

    # Weekly Rx by brand, HCP, territory
    "VW_RX_WEEKLY": """
        CREATE VIEW IF NOT EXISTS VW_RX_WEEKLY AS
        SELECT
            r.npi,
            p.first_name || ' ' || p.last_name     AS hcp_name,
            p.specialty,
            r.territory,
            r.brand,
            r.week_end_date,
            SUM(r.trx)                             AS total_trx,
            SUM(r.nrx)                             AS total_nrx,
            ROUND(AVG(r.market_share) * 100, 2)    AS avg_market_share_pct
        FROM RX_DATA r
        JOIN HCP_PROFILE p ON r.npi = p.npi
        GROUP BY r.npi, hcp_name, p.specialty, r.territory, r.brand, r.week_end_date
    """,

    # Coverage summary: tier breakdown by brand, payer, state
    "VW_COVERAGE_SUMMARY": """
        CREATE VIEW IF NOT EXISTS VW_COVERAGE_SUMMARY AS
        SELECT
            brand,
            payer,
            state,
            tier,
            pa_required,
            step_therapy,
            lives_covered,
            CASE
                WHEN tier = 'Tier 1 (Preferred)'     THEN 1
                WHEN tier = 'Tier 2 (Non-Preferred)'  THEN 2
                WHEN tier = 'Tier 3 (Specialty)'      THEN 3
                ELSE 4
            END                                     AS tier_rank
        FROM COVERAGE_DATA
    """,

    # Territory KPI rollup: reach + Rx + claims per territory per week
    "VW_TERRITORY_KPI": """
        CREATE VIEW IF NOT EXISTS VW_TERRITORY_KPI AS
        SELECT
            g.territory,
            g.region,
            g.brand,
            g.week_end_date,
            SUM(g.hcp_count)                       AS total_hcps,
            SUM(g.reached_hcp_count)               AS reached_hcps,
            ROUND(
                SUM(g.reached_hcp_count) * 100.0
                / NULLIF(SUM(g.hcp_count), 0), 1
            )                                      AS reach_rate_pct,
            SUM(g.total_trx)                       AS total_trx,
            SUM(g.total_nrx)                       AS total_nrx,
            SUM(g.total_claims)                    AS total_claims,
            ROUND(AVG(g.avg_market_share) * 100, 2) AS avg_market_share_pct
        FROM GEO_BREAKDOWN g
        GROUP BY g.territory, g.region, g.brand, g.week_end_date
    """,

    # HCP scorecard: reach + Rx + claims combined per HCP
    "VW_HCP_SCORECARD": """
        CREATE VIEW IF NOT EXISTS VW_HCP_SCORECARD AS
        SELECT
            p.npi,
            p.first_name || ' ' || p.last_name     AS hcp_name,
            p.specialty,
            p.territory,
            p.region,
            p.segment,
            p.decile,
            COUNT(DISTINCT rc.reach_id)            AS total_calls,
            SUM(rc.reach_flag)                     AS completed_calls,
            COALESCE(SUM(rx.trx), 0)               AS total_trx,
            COALESCE(SUM(rx.nrx), 0)               AS total_nrx,
            COALESCE(COUNT(DISTINCT cl.claim_id), 0) AS total_claims,
            COALESCE(SUM(cl.paid_amount), 0)       AS total_paid_amount,
            ROUND(COALESCE(AVG(rx.market_share), 0) * 100, 2) AS avg_market_share_pct
        FROM HCP_PROFILE p
        LEFT JOIN HCP_REACH    rc ON p.npi = rc.npi
        LEFT JOIN RX_DATA      rx ON p.npi = rx.npi
        LEFT JOIN CLAIMS_DATA  cl ON p.npi = cl.npi
        GROUP BY p.npi, hcp_name, p.specialty, p.territory,
                 p.region, p.segment, p.decile
    """,

    # Engagement summary: channel performance per brand per territory
    "VW_ENGAGEMENT_SUMMARY": """
        CREATE VIEW IF NOT EXISTS VW_ENGAGEMENT_SUMMARY AS
        SELECT
            territory,
            brand,
            channel,
            engagement_type,
            strftime('%Y-%m', engagement_date)     AS month,
            COUNT(*)                               AS total_engagements,
            COUNT(DISTINCT npi)                    AS unique_hcps,
            ROUND(AVG(duration_seconds) / 60.0, 1) AS avg_duration_min
        FROM HCP_ENGAGEMENT
        GROUP BY territory, brand, channel, engagement_type, month
    """,

    # Claims payer mix: payer distribution per brand per territory
    "VW_CLAIMS_PAYER_MIX": """
        CREATE VIEW IF NOT EXISTS VW_CLAIMS_PAYER_MIX AS
        SELECT
            territory,
            brand,
            payer,
            strftime('%Y-%m', fill_date)           AS month,
            COUNT(*)                               AS claim_count,
            SUM(claim_count)                       AS total_fills,
            SUM(days_supply)                       AS total_days_supply,
            ROUND(SUM(paid_amount), 2)             AS total_paid,
            ROUND(AVG(paid_amount), 2)             AS avg_paid_per_claim
        FROM CLAIMS_DATA
        GROUP BY territory, brand, payer, month
    """,
}


# ══════════════════════════════════════════════════════════════════════════
#  2. ROW-LEVEL SECURITY
#     In Snowflake this is a Row Access Policy on the table.
#     In SQLite we simulate it via:
#       a) A USER_TERRITORY mapping table
#       b) A ReadOnlyConnection class that wraps every query with
#          a territory filter WHERE clause
# ══════════════════════════════════════════════════════════════════════════

RLS_SETUP_SQL = """
-- Maps SSO users to their allowed territories (mirrors Snowflake USER_TERRITORY table)
CREATE TABLE IF NOT EXISTS USER_TERRITORY (
    user_id     TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'rep',   -- rep | manager | admin
    territory   TEXT,                          -- NULL = all territories (admin/manager)
    PRIMARY KEY (user_id, territory)
);
"""

# Seed some representative users
SEED_USERS = [
    # Reps: scoped to one territory
    ("rep.ne01@pharma.com",     "rep",     "NE-01"),
    ("rep.ne02@pharma.com",     "rep",     "NE-02"),
    ("rep.se01@pharma.com",     "rep",     "SE-01"),
    ("rep.mw01@pharma.com",     "rep",     "MW-01"),
    ("rep.wc01@pharma.com",     "rep",     "WC-01"),
    # Regional manager: two territories
    ("mgr.ne@pharma.com",       "manager", "NE-01"),
    ("mgr.ne@pharma.com",       "manager", "NE-02"),
    # Brand manager: all territories (admin)
    ("brand.mgr@pharma.com",    "admin",   None),
    ("medical.affairs@pharma.com","admin", None),
]

# Tables that carry a territory column → subject to RLS
RLS_TABLES = {
    "HCP_PROFILE",
    "HCP_REACH",
    "HCP_ENGAGEMENT",
    "RX_DATA",
    "CLAIMS_DATA",
    "GEO_BREAKDOWN",
    # Views
    "VW_HCP_REACH_MONTHLY",
    "VW_RX_WEEKLY",
    "VW_TERRITORY_KPI",
    "VW_HCP_SCORECARD",
    "VW_ENGAGEMENT_SUMMARY",
    "VW_CLAIMS_PAYER_MIX",
}


# ══════════════════════════════════════════════════════════════════════════
#  3. READ-ONLY CONNECTION WRAPPER
#     Simulates the Snowflake read-only service account.
#     - Only SELECT is permitted
#     - Every query against a territory-aware table gets an injected
#       WHERE territory IN (...) clause based on the logged-in user
#     - Full audit log written to AUDIT_LOG table
# ══════════════════════════════════════════════════════════════════════════

AUDIT_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS AUDIT_LOG (
    log_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         TEXT,
    query_sql       TEXT,
    rows_returned   INTEGER,
    executed_at     TEXT,
    duration_ms     INTEGER,
    error           TEXT
);
"""


class ReadOnlyConnection:
    """
    Wraps sqlite3 to enforce:
      1. SELECT-only (raises PermissionError on write attempts)
      2. Territory-scoped RLS injection
      3. Audit logging
    """

    FORBIDDEN = ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER",
                 "CREATE", "TRUNCATE", "REPLACE", "ATTACH")

    def __init__(self, user_id: str):
        self.user_id = user_id
        self._con = sqlite3.connect(DB_PATH)
        self._con.row_factory = sqlite3.Row
        self._territories = self._load_territories()
        self._role = self._load_role()

    def _load_territories(self) -> list[str] | None:
        """Returns list of territories, or None if admin (all access)."""
        cur = self._con.cursor()
        rows = cur.execute(
            "SELECT territory, role FROM USER_TERRITORY WHERE user_id = ?",
            (self.user_id,)
        ).fetchall()
        if not rows:
            raise PermissionError(f"Unknown user: {self.user_id}")
        # Admin / manager with NULL territory → full access
        if any(r["territory"] is None for r in rows):
            return None
        return [r["territory"] for r in rows]

    def _load_role(self) -> str:
        cur = self._con.cursor()
        row = cur.execute(
            "SELECT role FROM USER_TERRITORY WHERE user_id = ? LIMIT 1",
            (self.user_id,)
        ).fetchone()
        return row["role"] if row else "rep"

    def _validate_sql(self, sql: str):
        """Reject any non-SELECT statement."""
        cleaned = sql.strip().upper()
        # Strip leading comments
        while cleaned.startswith("--"):
            cleaned = cleaned.split("\n", 1)[-1].strip()
        if not cleaned.startswith("SELECT") and not cleaned.startswith("WITH"):
            raise PermissionError(
                f"Only SELECT queries are permitted. Got: {cleaned[:40]}"
            )
        for kw in self.FORBIDDEN:
            # Look for keyword as a whole word (not inside identifiers)
            import re
            if re.search(rf'\b{kw}\b', cleaned):
                raise PermissionError(
                    f"Forbidden keyword detected: {kw}"
                )

    def _inject_rls(self, sql: str) -> str:
        """
        If this user is scoped to specific territories, wrap their query
        so it only returns rows for their territories.

        Strategy: strip any trailing ORDER BY / LIMIT from the inner query
        (so they don't filter before RLS runs), wrap with WHERE territory IN (...),
        then re-append the ORDER BY / LIMIT on the outer query.
        """
        if self._territories is None:
            return sql  # admin — no restriction

        sql_upper = sql.upper()
        needs_rls = any(t in sql_upper for t in RLS_TABLES)
        if not needs_rls:
            return sql

        import re
        # Split off any trailing ORDER BY ... [LIMIT ...] so they apply AFTER the filter
        tail_match = re.search(r'((?:\s+ORDER\s+BY\s+.+?)?)((?:\s+LIMIT\s+\d+)?)$', sql, re.IGNORECASE | re.DOTALL)
        if tail_match:
            inner_sql = sql[:tail_match.start()]
            tail      = tail_match.group(0)
        else:
            inner_sql = sql
            tail      = ""

        placeholders = ",".join(f"'{t}'" for t in self._territories)
        wrapped = (
            f"SELECT * FROM (\n{inner_sql}\n) _rls_wrap "
            f"WHERE territory IN ({placeholders}){tail}"
        )
        return wrapped

    def execute(self, sql: str, params: tuple = ()) -> list[dict]:
        """
        Validate → inject RLS → execute → audit log → return results.
        """
        import time
        t0 = time.time()
        error_msg = None
        rows = []

        try:
            self._validate_sql(sql)
            safe_sql = self._inject_rls(sql)
            cur = self._con.cursor()
            cur.execute(safe_sql, params)
            rows = [dict(r) for r in cur.fetchall()]
        except Exception as e:
            error_msg = str(e)
            raise
        finally:
            duration_ms = int((time.time() - t0) * 1000)
            # Write audit log (bypass RLS — direct connection write)
            try:
                self._con.execute(
                    """INSERT INTO AUDIT_LOG
                       (user_id, query_sql, rows_returned, executed_at, duration_ms, error)
                       VALUES (?, ?, ?, datetime('now'), ?, ?)""",
                    (self.user_id, sql, len(rows), duration_ms, error_msg)
                )
                self._con.commit()
            except Exception:
                pass  # Never let audit failure break the query response

        return rows

    def close(self):
        self._con.close()

    # Context manager support
    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


# ══════════════════════════════════════════════════════════════════════════
#  SETUP RUNNER
# ══════════════════════════════════════════════════════════════════════════

def setup_best_practices():
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    print("── 1. Creating pre-aggregated views ────────────────────────────")
    for name, ddl in VIEWS.items():
        cur.execute(f"DROP VIEW IF EXISTS {name}")
        cur.execute(ddl)
        # Quick sanity: count rows returned by the view
        n = cur.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"  ✓  {name:<28} {n:>6} rows")

    print("\n── 2. Setting up row-level security tables ──────────────────────")
    cur.execute(RLS_SETUP_SQL)
    cur.execute("DELETE FROM USER_TERRITORY")  # reset on re-run
    cur.executemany(
        "INSERT OR IGNORE INTO USER_TERRITORY (user_id, role, territory) VALUES (?,?,?)",
        SEED_USERS
    )
    n = cur.execute("SELECT COUNT(DISTINCT user_id) FROM USER_TERRITORY").fetchone()[0]
    print(f"  ✓  USER_TERRITORY seeded — {n} users")

    print("\n── 3. Creating audit log table ──────────────────────────────────")
    cur.execute(AUDIT_TABLE_SQL)
    print("  ✓  AUDIT_LOG table ready")

    con.commit()
    con.close()
    print()


# ══════════════════════════════════════════════════════════════════════════
#  DEMO: run a few queries as different users to prove RLS works
# ══════════════════════════════════════════════════════════════════════════

def run_demo():
    print("── Demo: RLS in action ─────────────────────────────────────────\n")

    test_cases = [
        {
            "user":  "rep.ne01@pharma.com",
            "label": "NE-01 rep   (scoped to NE-01 only)",
            "sql":   "SELECT territory, COUNT(*) as hcps FROM HCP_PROFILE GROUP BY territory ORDER BY hcps DESC",
        },
        {
            "user":  "mgr.ne@pharma.com",
            "label": "NE manager  (scoped to NE-01 + NE-02)",
            "sql":   "SELECT territory, SUM(total_trx) as trx FROM VW_TERRITORY_KPI GROUP BY territory ORDER BY trx DESC LIMIT 5",
        },
        {
            "user":  "brand.mgr@pharma.com",
            "label": "Brand mgr   (admin — all territories)",
            "sql":   "SELECT territory, SUM(total_trx) as trx FROM VW_TERRITORY_KPI GROUP BY territory ORDER BY trx DESC LIMIT 5",
        },
        {
            "user":  "rep.ne01@pharma.com",
            "label": "NE-01 rep   trying a write (should FAIL)",
            "sql":   "INSERT INTO HCP_PROFILE VALUES ('999','Bad','Actor','Oncologist','X','X','X','NY','10001','NE-01','Northeast','A',10)",
        },
    ]

    for tc in test_cases:
        print(f"  User : {tc['label']}")
        print(f"  Query: {tc['sql'][:80]}...")
        try:
            with ReadOnlyConnection(tc["user"]) as conn:
                rows = conn.execute(tc["sql"])
            print(f"  ✓  Returned {len(rows)} rows:")
            for r in rows[:4]:
                print(f"      {dict(r)}")
        except PermissionError as e:
            print(f"  ✗  BLOCKED — {e}")
        except Exception as e:
            print(f"  ✗  ERROR — {e}")
        print()

    # Show audit log
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    print("── Audit log (last 6 entries) ──────────────────────────────────")
    for r in con.execute(
        "SELECT user_id, SUBSTR(query_sql,1,55) as sql, rows_returned, duration_ms, error FROM AUDIT_LOG ORDER BY log_id DESC LIMIT 6"
    ).fetchall():
        status = "ERR" if r["error"] else "OK "
        print(f"  [{status}] {r['user_id']:<30} | {r['duration_ms']:>3}ms | rows={r['rows_returned']:>4} | {r['sql']}")
    con.close()


if __name__ == "__main__":
    setup_best_practices()
    run_demo()
