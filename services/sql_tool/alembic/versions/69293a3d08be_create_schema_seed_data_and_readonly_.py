"""create schema seed data and readonly role

Revision ID: 69293a3d08be
Revises:
Create Date: 2026-07-18 21:55:43.608200

"""

import os
from datetime import date
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '69293a3d08be'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Must match the POSTGRES_DB name docker-compose.yml gives the sql_tool_db
# service — GRANT CONNECT ON DATABASE needs a literal database name.
_DATABASE_NAME = "sql_tool"


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "customers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "tool_call_log",
        sa.Column("call_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.String(), nullable=True),
        sa.Column("tool_name", sa.String(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("error_code", sa.String(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("call_id"),
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("order_date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.PrimaryKeyConstraint("id"),
    )

    _seed_sample_data()

    if bind.dialect.name == "postgresql":
        _create_readonly_role()


def downgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.execute("DROP ROLE IF EXISTS sql_tool_readonly")

    op.drop_table("orders")
    op.drop_table("tool_call_log")
    op.drop_table("products")
    op.drop_table("customers")


def _seed_sample_data() -> None:
    customers = sa.table(
        "customers",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("email", sa.String),
    )
    op.bulk_insert(
        customers,
        [
            {"id": 1, "name": "Alice Johnson", "email": "alice@example.com"},
            {"id": 2, "name": "Bob Smith", "email": "bob@example.com"},
            {"id": 3, "name": "Carla Diaz", "email": "carla@example.com"},
            {"id": 4, "name": "David Lee", "email": "david@example.com"},
            {"id": 5, "name": "Emma Brown", "email": "emma@example.com"},
        ],
    )

    products = sa.table(
        "products",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("price", sa.Numeric),
        sa.column("category", sa.String),
    )
    op.bulk_insert(
        products,
        [
            {"id": 1, "name": "Wireless Mouse", "price": 24.99, "category": "Electronics"},
            {"id": 2, "name": "Mechanical Keyboard", "price": 89.99, "category": "Electronics"},
            {"id": 3, "name": "Standing Desk", "price": 349.00, "category": "Furniture"},
            {"id": 4, "name": "Office Chair", "price": 199.50, "category": "Furniture"},
            {"id": 5, "name": "Notebook Set", "price": 12.75, "category": "Stationery"},
            {"id": 6, "name": "Desk Lamp", "price": 34.20, "category": "Furniture"},
        ],
    )

    orders = sa.table(
        "orders",
        sa.column("id", sa.Integer),
        sa.column("customer_id", sa.Integer),
        sa.column("product_id", sa.Integer),
        sa.column("quantity", sa.Integer),
        sa.column("order_date", sa.Date),
    )
    op.bulk_insert(
        orders,
        [
            {"id": 1, "customer_id": 1, "product_id": 1, "quantity": 2, "order_date": date(2026, 1, 5)},
            {"id": 2, "customer_id": 1, "product_id": 3, "quantity": 1, "order_date": date(2026, 1, 10)},
            {"id": 3, "customer_id": 2, "product_id": 2, "quantity": 1, "order_date": date(2026, 2, 1)},
            {"id": 4, "customer_id": 2, "product_id": 5, "quantity": 3, "order_date": date(2026, 2, 15)},
            {"id": 5, "customer_id": 3, "product_id": 4, "quantity": 1, "order_date": date(2026, 3, 2)},
            {"id": 6, "customer_id": 3, "product_id": 6, "quantity": 2, "order_date": date(2026, 3, 10)},
            {"id": 7, "customer_id": 4, "product_id": 1, "quantity": 1, "order_date": date(2026, 4, 1)},
            {"id": 8, "customer_id": 4, "product_id": 2, "quantity": 1, "order_date": date(2026, 4, 20)},
            {"id": 9, "customer_id": 5, "product_id": 3, "quantity": 1, "order_date": date(2026, 5, 5)},
            {"id": 10, "customer_id": 5, "product_id": 5, "quantity": 5, "order_date": date(2026, 5, 18)},
        ],
    )


def _create_readonly_role() -> None:
    # The real safety boundary for this service: a Postgres role that can
    # only SELECT from the sample data tables, and has no grants at all on
    # tool_call_log. Query execution (query_executor.py) connects as this
    # role, never as the elevated app role migrations run as — so even a bug
    # in app-level SQL validation can't cause damage.
    password = os.environ["SQL_TOOL_READONLY_PASSWORD"]
    escaped_password = password.replace("'", "''")

    op.execute(f"CREATE ROLE sql_tool_readonly LOGIN PASSWORD '{escaped_password}'")
    op.execute(f"GRANT CONNECT ON DATABASE {_DATABASE_NAME} TO sql_tool_readonly")
    op.execute("GRANT USAGE ON SCHEMA public TO sql_tool_readonly")
    op.execute("GRANT SELECT ON customers, products, orders TO sql_tool_readonly")
