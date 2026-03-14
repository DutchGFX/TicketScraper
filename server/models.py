from datetime import datetime, timezone

from . import db


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Event(db.Model):
    __tablename__ = "events"

    id = db.Column(db.String, primary_key=True)  # Ticketmaster event ID
    name = db.Column(db.String, nullable=False)
    url = db.Column(db.String)
    event_date = db.Column(db.DateTime)
    status = db.Column(db.String)  # onsale, offsale, etc.
    scrape_tickets = db.Column(db.Boolean, default=False, nullable=False)
    scraped_at = db.Column(db.DateTime)
    last_scrape_status = db.Column(db.String)  # "ok", "no_quickpicks", "blocked", "error"
    last_seat_count = db.Column(db.Integer)
    segment = db.Column(db.String)   # e.g. "Sports"
    genre = db.Column(db.String)     # e.g. "Basketball"
    subgenre = db.Column(db.String)  # e.g. "NBA"
    created_at = db.Column(db.DateTime, default=_utcnow)
    updated_at = db.Column(db.DateTime, default=_utcnow, onupdate=_utcnow)

    def to_dict(self) -> dict:
        return {
            "id"                : self.id,
            "name"              : self.name,
            "url"               : self.url,
            "event_date"        : self.event_date.isoformat() if self.event_date else None,
            "status"            : self.status,
            "scrape_tickets"    : self.scrape_tickets,
            "scraped_at"        : self.scraped_at.isoformat() if self.scraped_at else None,
            "last_scrape_status": self.last_scrape_status,
            "last_seat_count"   : self.last_seat_count,
        }

    def __repr__(self):
        return f"<Event {self.id} {self.name!r}>"


class ScraperCache(db.Model):
    __tablename__ = "scraper_cache"

    key = db.Column(db.String, primary_key=True)
    value = db.Column(db.Text, nullable=False)  # JSON
    updated_at = db.Column(db.DateTime, default=_utcnow, onupdate=_utcnow)
