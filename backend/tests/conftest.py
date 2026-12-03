import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

if TYPE_CHECKING:
    from tests.clients import Client

# Safe defaults so the app imports without a real environment.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("APP_SECRET_KEY", "test-secret-key-not-for-real-use-000000")
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://tsdc:tsdc@localhost:5432/tsdc_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
BACKEND = Path(__file__).resolve().parents[1]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="set TEST_DATABASE_URL to run database tests")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


def recreate_database(url_str: str) -> str:
    """Drop and recreate the database named in url_str. Test databases only."""
    url = make_url(url_str)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        c.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()
    return url.render_as_string(hide_password=False)


def alembic_upgrade(url: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
    )


@pytest.fixture(scope="session")
def migrated_db() -> str:
    url = recreate_database(TEST_DATABASE_URL)
    alembic_upgrade(url)
    return url


@pytest.fixture
def clean_db(migrated_db: str) -> Iterator[str]:
    eng = create_engine(migrated_db)
    with eng.begin() as c:
        c.execute(
            text(
                "TRUNCATE tds_entries, tds_challans, bank_statement_lines, bank_statement_imports, "
                "depreciation_lines, depreciation_runs, fixed_assets, "
                "platform_revenue_schedules, platform_payment_postings, "
                "platform_customers, platform_books, gstr2b_documents, gst_returns, "
                "fiscal_year_closes, "
                "adjustment_note_lines, "
                "adjustment_notes, "
                "settlement_allocations, settlements, expenses, supplier_bill_lines, "
                "supplier_bills, sales_invoice_lines, sales_invoices, "
                "accounting_sequences, journal_lines, journal_entries, accounts, "
                "accounting_settings, "
                "lead_capture, lead_activities, leads, "
                "market_payment_events, market_order_lines, market_orders, "
                "market_proposal_lines, market_proposals, market_rfq_invites, market_rfq_lines, "
                "market_rfqs, market_listings, market_settings, supplier_profiles, "
                "purchase_order_lines, purchase_orders, quote_lines, quote_requests, "
                "purchase_request_lines, purchase_requests, "
                "stock_movements, stock_balances, inventory_items, warehouses, "
                "tsd_stock_access, tsd_stock_settings, provider_plans, "
                "payments, payment_events, subscriptions, plans, "
                "documents, bom_price_snapshots, bom_lines, bom_headers, "
                "calculation_runs, login_attempts, sessions, memberships, invitations, "
                "organization_branding, project_revisions, projects, sites, "
                "customer_contacts, customers, "
                "catalogue_import_rows, catalogue_import_jobs, "
                "supplier_offers, suppliers, "
                "product_specification_versions, products, manufacturers, stored_files, "
                "users, organizations CASCADE"
            )
        )
        c.execute(text("INSERT INTO tsd_stock_settings (id) VALUES (true)"))
        c.execute(text("INSERT INTO market_settings (id) VALUES (true)"))
    eng.dispose()
    yield migrated_db


@pytest.fixture
def new_client(clean_db: str) -> "Iterator[Callable[[], Client]]":
    """Make simulated browsers (separate cookie jars); all are closed after the test."""
    from tests.clients import Client

    made: list[Client] = []

    def make() -> Client:
        cl = Client()
        made.append(cl)
        return cl

    yield make
    for cl in made:
        cl.c.close()
