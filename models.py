"""SQLAlchemy models for podcast database persistence."""

import pathlib
import typing

from sqlalchemy import (
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
)

from alembic import command
from alembic.config import Config

ALEMBIC_FOLDER = pathlib.Path(__file__).parent / "alembic"

# Stored in SQLite's user_version, which is 0 for a new database.
SHOWS_SAVED_VERSION = 1


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""

    pass


class ShowModel(Base):
    """SQLAlchemy model for podcast shows."""

    __tablename__ = "shows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    # Stored instead of being derived from the episodes, since episodes are removed
    # once they've been listened to and the numbering must carry on regardless.
    next_index: Mapped[typing.Optional[int]] = mapped_column(Integer, nullable=True)

    episodes: Mapped[list["EpisodeModel"]] = relationship(
        "EpisodeModel",
        back_populates="show",
        cascade="all, delete-orphan",
        order_by="EpisodeModel.id",
    )


class EpisodeModel(Base):
    """SQLAlchemy model for podcast episodes."""

    __tablename__ = "episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    show_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("shows.id", ondelete="CASCADE"), nullable=False
    )
    path: Mapped[str] = mapped_column(String, nullable=False)
    episode_index: Mapped[int] = mapped_column(Integer, nullable=False)
    duration: Mapped[int] = mapped_column(Integer, nullable=False)
    modification_time: Mapped[int] = mapped_column(Integer, nullable=False)

    show: Mapped["ShowModel"] = relationship("ShowModel", back_populates="episodes")

    __table_args__ = (UniqueConstraint("show_id", "path", name="uq_show_episode_path"),)


def get_engine(db_path: pathlib.Path) -> Engine:
    """Create a SQLAlchemy engine for the given database path.

    Args:
        db_path: Path to the SQLite database file.

    Returns:
        SQLAlchemy Engine instance.
    """
    return create_engine(f"sqlite:///{db_path}", echo=False)


def init_db(engine: Engine) -> None:
    """Initialize the database by creating all tables.

    Args:
        engine: SQLAlchemy Engine instance.
    """
    Base.metadata.create_all(engine)


def upgrade_db(engine: Engine) -> None:
    """Create the database, or bring an existing one up to the latest schema.

    Args:
        engine: SQLAlchemy Engine instance.
    """
    config = Config()
    # Alembic treats % as interpolation in option values, so it has to be escaped.
    config.set_main_option("script_location", str(ALEMBIC_FOLDER).replace("%", "%%"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def mark_shows_saved(session: Session) -> None:
    """Record, as part of the current transaction, that shows have been saved."""
    session.execute(text(f"PRAGMA user_version = {SHOWS_SAVED_VERSION}"))


def have_shows_been_saved(session: Session) -> bool:
    """Return whether shows were ever saved, even if there are none now."""
    return bool(session.execute(text("PRAGMA user_version")).scalar_one())
