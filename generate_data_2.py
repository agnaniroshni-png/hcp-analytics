"""
Pharma HCP Analytics — Dummy Data Generator
Generates all 7 tables into pharma_analytics.db (SQLite)
"""

import sqlite3
import random
import math
from datetime import date, timedelta
from faker import Faker

fake = Faker()
random.seed(42)
Faker.seed(42)

DB_PATH = "/home/claude/pharma_analytics.db"

# ── Reference data ─────────────────────────────────────────────────────────
SPECIALTIES = [
    "Oncologist", "Cardiologist", "Endocrinologist", "Rheumatologist",
    "Neurologist", "Pulmonologist", "Nephrologist", "Gastroenterologist",
    "Primary Care", "Internal Medicine"
]

TERRITORIES = [
    "NE-01", "NE-02", "SE-01", "SE-02", "MW-01", "MW-02",
    "SW-01", "SW-02", "WC-01", "WC-02"
]

TERRITORY_REGION = {
    "NE-01": "Northeast", "NE-02": "Northeast",
    "SE-01": "Southeast", "SE-02": "Southeast",
    "MW-01": "Midwest",   "MW-02": "Midwest",
    "SW-01": "Southwest", "SW-02": "Southwest",
    "WC-01": "West Coast","WC-02": "West Coast",
}

TERRITORY_STATES = {
    "NE-01": ["NY", "CT", "MA"], "NE-02": ["NJ", "PA", "DE"],
    "SE-01": ["FL", "GA", "SC"], "SE-02": ["NC", "VA", "TN"],
    "MW-01": ["IL", "OH", "MI"], "MW-02": ["MN", "WI", "IN"],
    "SW-01": ["TX", "AZ", "NM"], "SW-02": ["CO", "UT", "NV"],
    "WC-01": ["CA", "OR", "WA"], "WC-02": ["CA", "AK", "HI"],
}

BRANDS = ["LUMAVEX", "CARDIVEX", "NEUROVEX"]
GENERICS = ["lumavex-generic", "cardivex-generic", "neurovex-generic"]

PAYERS = [
    "UnitedHealth", "Anthem", "Aetna", "Cigna", "Humana",
    "BlueCross", "Medicaid", "Medicare", "Molina", "Centene"
]

CALL_TYPES = ["In-Person", "Virtual", "Phone", "Email", "Conference"]

FORMULARY_TIERS = ["Tier 1 (Preferred)", "Tier 2 (Non-Preferred)", "Tier 3 (Specialty)", "Not Covered"]

NDC_MAP = {
    "LUMAVEX":  "12345-001-01",
    "CARDIVEX": "12345-002-01",
    "NEUROVEX": "12345-003-01",
}

REPS = [f"REP-{str(i).zfill(3)}" for i in range(1, 21)]  # 20 reps

# ── Helpers ────────────────────────────────────────────────────────────────
def rand_date(start_days_ago=365, end_days_ago=0):
    start = date.today() - timedelta(days=start_days_ago)
    end   = date.today() - timedelta(days=end_days_ago)
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, max(delta, 0)))

def week_end_date(d):
    """Return the Friday on or after date d"""
    days_ahead = 4 - d.weekday()  # Friday = 4
    if days_ahead < 0:
        days_ahead += 7
    return d + timedelta(days=days_ahead)

def generate_npi():
    return str(random.randint(1000000000, 1999999999))

# ── 1. HCP_PROFILE (200 rows) ──────────────────────────────────────────────
def create_hcp_profile(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS HCP_PROFILE (
            npi            TEXT PRIMARY KEY,
            first_name     TEXT,
            last_name      TEXT,
            specialty      TEXT,
            practice_name  TEXT,
            address        TEXT,
            city           TEXT,
            state          TEXT,
            zip            TEXT,
            territory      TEXT,
            region         TEXT,
            segment        TEXT,   -- A/B/C based on prescribing potential
            decile         INTEGER -- 1-10 prescribing decile
        )
    """)

    rows = []
    for _ in range(200):
        territory = random.choice(TERRITORIES)
        state     = random.choice(TERRITORY_STATES[territory])
        decile    = random.randint(1, 10)
        segment   = "A" if decile >= 8 else ("B" if decile >= 5 else "C")
        rows.append((
            generate_npi(),
            fake.first_name(),
            fake.last_name(),
            random.choice(SPECIALTIES),
            fake.company() + " Medical",
            fake.street_address(),
            fake.city(),
            state,
            fake.zipcode(),
            territory,
            TERRITORY_REGION[territory],
            segment,
            decile,
        ))

    cur.executemany("""
        INSERT OR IGNORE INTO HCP_PROFILE
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  HCP_PROFILE:    {len(rows)} rows")
    return [r[0] for r in rows]   # return list of NPIs


# ── 2. HCP_REACH (call activity, ~2000 rows) ──────────────────────────────
def create_hcp_reach(cur, npis):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS HCP_REACH (
            reach_id    INTEGER PRIMARY KEY AUTOINCREMENT,
            npi         TEXT,
            rep_id      TEXT,
            call_date   TEXT,
            call_type   TEXT,
            territory   TEXT,
            specialty   TEXT,
            reach_flag  INTEGER,  -- 1 = completed, 0 = no-contact
            notes       TEXT
        )
    """)

    # Look up territory + specialty per NPI
    npi_meta = {r[0]: (r[9], r[3]) for r in cur.execute(
        "SELECT npi, first_name, last_name, specialty, practice_name, address, city, state, zip, territory FROM HCP_PROFILE"
    ).fetchall()}

    rows = []
    while len(rows) < 2000:
        npi = random.choice(npis)
        territory, specialty = npi_meta[npi]
        rep_id = random.choice(REPS)
        rows.append((
            npi,
            rep_id,
            str(rand_date(365)),
            random.choice(CALL_TYPES),
            territory,
            specialty,
            1 if random.random() > 0.15 else 0,
            fake.sentence(nb_words=8),
        ))

    cur.executemany("""
        INSERT INTO HCP_REACH
        (npi, rep_id, call_date, call_type, territory, specialty, reach_flag, notes)
        VALUES (?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  HCP_REACH:      {len(rows)} rows")


# ── 3. HCP_ENGAGEMENT (digital + event, ~2000 rows) ───────────────────────
def create_hcp_engagement(cur, npis):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS HCP_ENGAGEMENT (
            engagement_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            npi                 TEXT,
            engagement_date     TEXT,
            channel             TEXT,   -- Email / Webinar / Congress / Portal
            engagement_type     TEXT,   -- Open / Click / Attend / Download
            brand               TEXT,
            campaign            TEXT,
            duration_seconds    INTEGER,
            territory           TEXT
        )
    """)

    CHANNELS = ["Email", "Webinar", "Congress", "Portal", "Rep Triggered Email"]
    ENG_TYPES = {
        "Email":               ["Open", "Click", "Unsubscribe"],
        "Webinar":             ["Registered", "Attended", "Partial"],
        "Congress":            ["Attended", "Booth Visit", "Symposium"],
        "Portal":              ["Login", "Download", "Video View"],
        "Rep Triggered Email": ["Open", "Click"],
    }
    CAMPAIGNS = ["Launch 2024", "MOA Awareness", "Real World Evidence", "HCP Peer Program", "KOL Webinar Series"]

    npi_territory = {r[0]: r[9] for r in cur.execute(
        "SELECT npi, first_name, last_name, specialty, practice_name, address, city, state, zip, territory FROM HCP_PROFILE"
    ).fetchall()}

    rows = []
    while len(rows) < 2000:
        npi     = random.choice(npis)
        channel = random.choice(CHANNELS)
        rows.append((
            npi,
            str(rand_date(365)),
            channel,
            random.choice(ENG_TYPES[channel]),
            random.choice(BRANDS),
            random.choice(CAMPAIGNS),
            random.randint(0, 1800),
            npi_territory.get(npi, "NE-01"),
        ))

    cur.executemany("""
        INSERT INTO HCP_ENGAGEMENT
        (npi, engagement_date, channel, engagement_type, brand, campaign, duration_seconds, territory)
        VALUES (?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  HCP_ENGAGEMENT: {len(rows)} rows")


# ── 4. RX_DATA (weekly prescriptions, ~2000 rows) ─────────────────────────
def create_rx_data(cur, npis):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS RX_DATA (
            rx_id           INTEGER PRIMARY KEY AUTOINCREMENT,
            npi             TEXT,
            brand           TEXT,
            week_end_date   TEXT,
            trx             INTEGER,  -- total Rx (new + refills)
            nrx             INTEGER,  -- new Rx only
            market_share    REAL,     -- 0.0-1.0
            territory       TEXT,
            specialty       TEXT
        )
    """)

    npi_meta = {r[0]: (r[9], r[3]) for r in cur.execute(
        "SELECT npi, first_name, last_name, specialty, practice_name, address, city, state, zip, territory FROM HCP_PROFILE"
    ).fetchall()}

    # Generate weekly dates for last 52 weeks
    weeks = []
    d = date.today()
    for _ in range(52):
        d -= timedelta(weeks=1)
        weeks.append(str(week_end_date(d)))

    rows = []
    # Each HCP writes Rx for ~1-2 brands, ~5-15 random weeks
    for npi in npis:
        territory, specialty = npi_meta[npi]
        for brand in random.sample(BRANDS, k=random.randint(1, 2)):
            for week in random.sample(weeks, k=random.randint(5, 15)):
                trx = random.randint(1, 25)
                nrx = random.randint(0, trx)
                rows.append((
                    npi, brand, week, trx, nrx,
                    round(random.uniform(0.05, 0.65), 3),
                    territory, specialty,
                ))
        if len(rows) >= 2000:
            break

    # Top up if under 2000
    while len(rows) < 2000:
        npi = random.choice(npis)
        territory, specialty = npi_meta[npi]
        brand = random.choice(BRANDS)
        trx = random.randint(1, 25)
        rows.append((
            npi, brand, random.choice(weeks),
            trx, random.randint(0, trx),
            round(random.uniform(0.05, 0.65), 3),
            territory, specialty,
        ))

    cur.executemany("""
        INSERT INTO RX_DATA
        (npi, brand, week_end_date, trx, nrx, market_share, territory, specialty)
        VALUES (?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  RX_DATA:        {len(rows)} rows")


# ── 5. CLAIMS_DATA (~2000 rows) ───────────────────────────────────────────
def create_claims_data(cur, npis):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS CLAIMS_DATA (
            claim_id        INTEGER PRIMARY KEY AUTOINCREMENT,
            npi             TEXT,
            payer           TEXT,
            brand           TEXT,
            ndc             TEXT,
            claim_count     INTEGER,
            days_supply     INTEGER,
            fill_date       TEXT,
            territory       TEXT,
            paid_amount     REAL
        )
    """)

    npi_territory = {r[0]: r[9] for r in cur.execute(
        "SELECT npi, first_name, last_name, specialty, practice_name, address, city, state, zip, territory FROM HCP_PROFILE"
    ).fetchall()}

    rows = []
    while len(rows) < 2000:
        npi   = random.choice(npis)
        brand = random.choice(BRANDS)
        rows.append((
            npi,
            random.choice(PAYERS),
            brand,
            NDC_MAP[brand],
            random.randint(1, 10),
            random.choice([30, 60, 90]),
            str(rand_date(365)),
            npi_territory.get(npi, "NE-01"),
            round(random.uniform(200, 2500), 2),
        ))

    cur.executemany("""
        INSERT INTO CLAIMS_DATA
        (npi, payer, brand, ndc, claim_count, days_supply, fill_date, territory, paid_amount)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  CLAIMS_DATA:    {len(rows)} rows")


# ── 6. COVERAGE_DATA (formulary, ~300 rows) ───────────────────────────────
def create_coverage_data(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS COVERAGE_DATA (
            coverage_id     INTEGER PRIMARY KEY AUTOINCREMENT,
            brand           TEXT,
            payer           TEXT,
            state           TEXT,
            tier            TEXT,
            pa_required     INTEGER,  -- 1 = yes, 0 = no
            step_therapy     INTEGER,  -- 1 = yes, 0 = no
            effective_date  TEXT,
            lives_covered   INTEGER
        )
    """)

    all_states = list({s for states in TERRITORY_STATES.values() for s in states})
    rows = []
    for brand in BRANDS:
        for payer in PAYERS:
            for state in random.sample(all_states, k=random.randint(5, len(all_states))):
                tier = random.choice(FORMULARY_TIERS)
                rows.append((
                    brand, payer, state, tier,
                    1 if tier in ["Tier 3 (Specialty)", "Not Covered"] else 0,
                    1 if random.random() > 0.7 else 0,
                    str(rand_date(730, 30)),
                    random.randint(50000, 2000000),
                ))

    cur.executemany("""
        INSERT INTO COVERAGE_DATA
        (brand, payer, state, tier, pa_required, step_therapy, effective_date, lives_covered)
        VALUES (?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  COVERAGE_DATA:  {len(rows)} rows")


# ── 7. GEO_BREAKDOWN (~2000 rows, territory × week rollups) ───────────────
def create_geo_breakdown(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS GEO_BREAKDOWN (
            geo_id          INTEGER PRIMARY KEY AUTOINCREMENT,
            territory       TEXT,
            region          TEXT,
            state           TEXT,
            week_end_date   TEXT,
            brand           TEXT,
            hcp_count       INTEGER,
            reached_hcp_count INTEGER,
            total_trx       INTEGER,
            total_nrx       INTEGER,
            total_claims    INTEGER,
            avg_market_share REAL
        )
    """)

    weeks = []
    d = date.today()
    for _ in range(52):
        d -= timedelta(weeks=1)
        weeks.append(str(week_end_date(d)))

    rows = []
    for territory in TERRITORIES:
        region = TERRITORY_REGION[territory]
        for state in TERRITORY_STATES[territory]:
            for brand in BRANDS:
                for week in random.sample(weeks, k=random.randint(30, 52)):
                    hcp_count = random.randint(10, 40)
                    rows.append((
                        territory, region, state, week, brand,
                        hcp_count,
                        random.randint(int(hcp_count * 0.4), hcp_count),
                        random.randint(50, 800),
                        random.randint(10, 200),
                        random.randint(20, 500),
                        round(random.uniform(0.05, 0.55), 3),
                    ))

    cur.executemany("""
        INSERT INTO GEO_BREAKDOWN
        (territory, region, state, week_end_date, brand,
         hcp_count, reached_hcp_count, total_trx, total_nrx, total_claims, avg_market_share)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    print(f"  GEO_BREAKDOWN:  {len(rows)} rows")


# ── Main ───────────────────────────────────────────────────────────────────
def main():
    import os
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()

    print("Generating pharma_analytics.db ...\n")

    npis = create_hcp_profile(cur)
    create_hcp_reach(cur, npis)
    create_hcp_engagement(cur, npis)
    create_rx_data(cur, npis)
    create_claims_data(cur, npis)
    create_coverage_data(cur)
    create_geo_breakdown(cur)

    con.commit()

    # Print quick summary
    print("\n── Row counts ──────────────────────────────")
    for table in ["HCP_PROFILE","HCP_REACH","HCP_ENGAGEMENT",
                  "RX_DATA","CLAIMS_DATA","COVERAGE_DATA","GEO_BREAKDOWN"]:
        n = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<20} {n:>6} rows")

    print(f"\nDatabase saved to: {DB_PATH}")
    print(f"File size: {os.path.getsize(DB_PATH) / 1024:.1f} KB")
    con.close()

if __name__ == "__main__":
    main()
