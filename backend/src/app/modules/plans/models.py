"""Tables owned by the plans module."""

from sqlalchemy import BigInteger
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.database import Base


class PlanLimit(Base):
    """One limit of one plan, e.g. ``free`` allows 3 ``chatbots``. Platform-wide."""

    __tablename__ = "plan_limits"

    plan_key: Mapped[str] = mapped_column(primary_key=True)
    limit_key: Mapped[str] = mapped_column(primary_key=True)
    limit_value: Mapped[int] = mapped_column(BigInteger)
