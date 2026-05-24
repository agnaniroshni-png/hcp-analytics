"""
main.py
FastAPI backend for the HCP Analytics chat interface.

Endpoints:
  POST /login          → exchange email+password for a JWT
  GET  /health         → liveness check
  GET  /me             → who am I? (decoded JWT)
  POST /query          → run a SELECT query (RLS enforced)
  GET  /schema         → list all tables and views
  GET  /tables/{name}  → preview first 20 rows of a table/view
"""

from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import time

from auth     import create_token, get_current_user, DEMO_USERS
from database import get_connection, init_db

# ── App setup ─────────────────────────────────────────────────────────────
app = FastAPI(
    title       = "HCP Analytics API",
    description = "Pharma analytics backend — Snowflake-ready, SQLite-powered for dev",
    version     = "1.0.0",
)

# Allow the React frontend (localhost:5173 or 3000) to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins     = ["http://localhost:3000", "http://localhost:5173", "http://localhost:8000"],
    allow_credentials = True,
    allow_methods     = ["*"],
    allow_headers     = ["*"],
)

# Run DB setup (create views, RLS table, audit log) once at startup
@app.on_event("startup")
def startup():
    print("Initialising database views and RLS...")
    init_db()
    print("Database ready.")


# ══════════════════════════════════════════════════════════════════════════
#  REQUEST / RESPONSE MODELS
# ══════════════════════════════════════════════════════════════════════════

class LoginRequest(BaseModel):
    user_id:  str   # e.g. "rep.ne01@pharma.com"
    password: str   # "demo123" for all demo users

class LoginResponse(BaseModel):
    token:     str
    user_id:   str
    role:      str
    territory: Optional[str]

class QueryRequest(BaseModel):
    sql: str        # A SELECT statement to run

class QueryResponse(BaseModel):
    data:     list  # List of row dicts
    columns:  list  # Column names in order
    row_count: int
    sql_ran:  str   # The actual SQL executed (post RLS injection)
    duration_ms: int


# ══════════════════════════════════════════════════════════════════════════
#  ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════

# ── 1. Login ──────────────────────────────────────────────────────────────
@app.post("/login", response_model=LoginResponse, tags=["Auth"])
def login(body: LoginRequest):
    """
    Exchange email + password for a JWT.
    All demo users have password: demo123

    Try these users:
    - rep.ne01@pharma.com    (rep, NE-01 only)
    - mgr.ne@pharma.com      (manager, NE-01 + NE-02)
    - brand.mgr@pharma.com   (admin, all territories)
    """
    user = DEMO_USERS.get(body.user_id)
    if not user or user["password"] != body.password:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_token(body.user_id)
    return LoginResponse(
        token     = token,
        user_id   = body.user_id,
        role      = user["role"],
        territory = user["territory"],
    )


# ── 2. Health check ───────────────────────────────────────────────────────
@app.get("/health", tags=["System"])
def health():
    """Liveness check — returns ok if the server is running."""
    return {"status": "ok", "version": "1.0.0"}


# ── 3. Who am I ───────────────────────────────────────────────────────────
@app.get("/me", tags=["Auth"])
def me(user = Depends(get_current_user)):
    """
    Returns the decoded JWT payload — useful for the frontend
    to know the user's role and territory without storing them separately.
    """
    return {
        "user_id":   user["sub"],
        "role":      user["role"],
        "territory": user["territory"],
    }


# ── 4. Run a query ────────────────────────────────────────────────────────
@app.post("/query", response_model=QueryResponse, tags=["Data"])
def run_query(body: QueryRequest, user = Depends(get_current_user)):
    """
    Execute a SELECT query against the pharma analytics database.

    - Only SELECT statements are accepted
    - Results are automatically filtered to the user's territory (RLS)
    - Every query is written to AUDIT_LOG

    Example queries to try:
    ```sql
    SELECT * FROM VW_HCP_SCORECARD LIMIT 10
    SELECT territory, SUM(total_trx) as trx FROM VW_TERRITORY_KPI GROUP BY territory
    SELECT specialty, COUNT(*) as hcps FROM HCP_PROFILE GROUP BY specialty
    ```
    """
    user_id = user["sub"]
    t0 = time.time()

    try:
        with get_connection(user_id) as conn:
            rows = conn.execute(body.sql)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Query error: {str(e)}")

    duration_ms = int((time.time() - t0) * 1000)
    columns = list(rows[0].keys()) if rows else []

    return QueryResponse(
        data        = rows,
        columns     = columns,
        row_count   = len(rows),
        sql_ran     = body.sql,
        duration_ms = duration_ms,
    )


# ── 5. List tables and views ──────────────────────────────────────────────
@app.get("/schema", tags=["Data"])
def get_schema(user = Depends(get_current_user)):
    """
    Returns all tables and views available in the database.
    Useful for the chat UI to know what data is queryable.
    """
    user_id = user["sub"]
    sql = """
        SELECT name, type
        FROM sqlite_master
        WHERE type IN ('table','view')
          AND name NOT IN ('sqlite_sequence','USER_TERRITORY','AUDIT_LOG')
        ORDER BY type DESC, name ASC
    """
    with get_connection(user_id) as conn:
        rows = conn.execute(sql)
    return {"schema": rows}


# ── 6. Preview a table or view ────────────────────────────────────────────
@app.get("/tables/{table_name}", tags=["Data"])
def preview_table(table_name: str, user = Depends(get_current_user)):
    """
    Returns the first 20 rows of any table or view.
    Handy for exploring the data before writing a full query.
    """
    # Whitelist to prevent injection via URL parameter
    ALLOWED = {
        "HCP_PROFILE","HCP_REACH","HCP_ENGAGEMENT","RX_DATA",
        "CLAIMS_DATA","COVERAGE_DATA","GEO_BREAKDOWN",
        "VW_HCP_REACH_MONTHLY","VW_RX_WEEKLY","VW_COVERAGE_SUMMARY",
        "VW_TERRITORY_KPI","VW_HCP_SCORECARD",
        "VW_ENGAGEMENT_SUMMARY","VW_CLAIMS_PAYER_MIX",
    }
    name_upper = table_name.upper()
    if name_upper not in ALLOWED:
        raise HTTPException(status_code=404, detail=f"Table '{table_name}' not found")

    user_id = user["sub"]
    with get_connection(user_id) as conn:
        rows = conn.execute(f"SELECT * FROM {name_upper} LIMIT 20")

    columns = list(rows[0].keys()) if rows else []
    return {"table": name_upper, "columns": columns, "rows": rows, "row_count": len(rows)}
