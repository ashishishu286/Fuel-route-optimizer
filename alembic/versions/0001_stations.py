"""Create the station table and bounding-box index."""

import sqlalchemy as sa

from alembic import op

revision = "0001_stations"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "planner_station",
        sa.Column("opis_id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("address", sa.String(160), nullable=False),
        sa.Column("city", sa.String(80), nullable=False),
        sa.Column("state", sa.String(2), nullable=False),
        sa.Column("price", sa.Numeric(12, 8), nullable=False),
        sa.Column("latitude", sa.Double, nullable=False),
        sa.Column("longitude", sa.Double, nullable=False),
        sa.CheckConstraint("opis_id >= 0", name="planner_station_opis_id_check"),
        sa.CheckConstraint("price > 0", name="positive_price"),
    )
    op.create_index("station_bbox_idx", "planner_station", ["longitude", "latitude"])


def downgrade() -> None:
    op.drop_table("planner_station")
