from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


REQUIRED_APP_TABLES = (
    "users",
    "pengepul",
    "pabrik",
    "pembelian",
    "lots",
    "kloter_pengeringan",
    "kloter_pengeringan_lots",
    "kloter_penggilingan",
    "kloter_penggilingan_lots",
    "hasil_produksi",
    "penjualan",
    "mutasi_stok",
    "biaya_operasional",
    "audit_logs",
    "schema_migrations",
)


def _database_url() -> str:
    url = make_url(settings.database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    return url.render_as_string(hide_password=False)


engine = create_engine(
    _database_url(),
    pool_pre_ping=True,
    pool_recycle=300,
)


@event.listens_for(engine, "connect")
def set_app_search_path(dbapi_connection, _connection_record):
    """Prioritize the application schema for every new pooled DB connection.

    Supabase poolers may ignore PostgreSQL startup options such as search_path,
    so set it after the physical connection has been established.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET search_path TO app, public")
    finally:
        cursor.close()



@event.listens_for(Session, "after_begin")
def set_app_search_path_for_transaction(_session, _transaction, connection):
    """Set the app schema on the exact connection used by each DB transaction.

    Transaction-pooling proxies can reset connection-level session settings.
    SET LOCAL is scoped to the current transaction, so unqualified app table
    queries reliably resolve against the app schema for each request.
    """
    connection.exec_driver_sql("SET LOCAL search_path TO app, public")

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database() -> bool:
    """Verify connectivity and the complete application schema, not only SELECT 1."""
    checks = ", ".join(
        f"to_regclass('app.{table}') AS {table}" for table in REQUIRED_APP_TABLES
    )
    with engine.connect() as connection:
        row = connection.execute(text(f"SELECT {checks}")).mappings().one()
    missing = [table for table in REQUIRED_APP_TABLES if row[table] is None]
    if missing:
        raise RuntimeError(
            "Schema app belum lengkap. Tabel tidak ditemukan: " + ", ".join(missing)
        )
    return True
