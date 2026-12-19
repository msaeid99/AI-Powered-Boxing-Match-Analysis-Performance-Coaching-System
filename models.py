import uuid

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from db import Base


class MatchRow(Base):
    __tablename__ = "matches"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(100))
    ruleset: Mapped[str] = mapped_column(String(40))
    rounds: Mapped[int]
    p1_name: Mapped[str]
    p2_name: Mapped[str]