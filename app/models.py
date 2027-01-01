from decimal import Decimal

from sqlalchemy import CheckConstraint, Double, Index, Numeric, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Station(Base):
    """One row per US OPIS ID. The ID comes from the CSV."""

    __tablename__ = "planner_station"
    __table_args__ = (
        CheckConstraint("opis_id >= 0", name="planner_station_opis_id_check"),
        CheckConstraint("price > 0", name="positive_price"),
        Index("station_bbox_idx", "longitude", "latitude"),
    )

    opis_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120), default="")
    address: Mapped[str] = mapped_column(String(160), default="")
    city: Mapped[str] = mapped_column(String(80), default="")
    state: Mapped[str] = mapped_column(String(2), default="")
    price: Mapped[Decimal] = mapped_column(Numeric(12, 8))
    latitude: Mapped[float] = mapped_column(Double)
    longitude: Mapped[float] = mapped_column(Double)
