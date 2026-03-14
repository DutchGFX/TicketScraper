from datetime import datetime, timezone

from flask import Blueprint, jsonify, request

import json

from .. import db
from ..models import Event, ScraperCache, TMOffer

api_bp = Blueprint("api", __name__)


@api_bp.route("/events")
def events():
    events_ = Event.query.order_by(Event.event_date.asc()).all()
    return jsonify([e.to_dict() for e in events_])


@api_bp.route("/events/scrape-urls")
def scrape_urls():
    rows = (
        Event.query
        .filter_by(scrape_tickets=True)
        .filter(Event.url.like("https://www.ticketmaster.com/%"))
        .filter(Event.event_date >= datetime.now(timezone.utc).replace(tzinfo=None))
        .order_by(Event.event_date.asc())
        .with_entities(Event.url, Event.last_scrape_status, Event.last_seat_count)
        .all()
    )
    urls = [url for url, status, seats in rows if not (status == "ok" and seats == 0)]
    skipped = len(rows) - len(urls)
    return jsonify({"urls": urls, "skipped": skipped})


@api_bp.route("/events/<string:event_id>")
def event(event_id):
    return jsonify(db.get_or_404(Event, event_id).to_dict())


@api_bp.route("/events/<string:event_id>/toggle-scrape", methods=["POST"])
def toggle_scrape(event_id):
    event_ = db.get_or_404(Event, event_id)
    event_.scrape_tickets = not event_.scrape_tickets
    db.session.commit()
    return jsonify({"scrape_tickets": event_.scrape_tickets})


@api_bp.route("/events/bulk-enable-scrape", methods=["POST"])
def bulk_enable_scrape():
    data = request.get_json(force=True)
    event_ids = data.get("event_ids", [])
    enabled = data.get("scrape_tickets")
    Event.query.filter(Event.id.in_(event_ids)).update({"scrape_tickets": enabled}, synchronize_session=False)
    db.session.commit()
    return jsonify({"updated": len(event_ids), "scrape_tickets": enabled})


@api_bp.route("/cache/<string:key>")
def get_cache(key):
    row = ScraperCache.query.get(key)
    return jsonify(json.loads(row.value) if row else None)


@api_bp.route("/cache/<string:key>", methods=["POST"])
def set_cache(key):
    if not (row := ScraperCache.query.get(key)):
        row = ScraperCache(key=key)
        db.session.add(row)
    row.value = json.dumps(request.get_json(force=True))
    db.session.commit()
    return jsonify({"ok": True})


@api_bp.route("/events/scrape-result", methods=["POST"])
def scrape_result():
    data = request.get_json(force=True)
    url = data.get("url")
    event = Event.query.filter_by(url=url).first_or_404(description=f"No event with url={url}")
    event.last_scrape_status = data.get("status")
    event.last_seat_count = data.get("seat_count")
    event.scraped_at = datetime.fromisoformat(raw_ts) if (raw_ts := data.get("scraped_at")) else None

    if (offers := data.get("offers")) is not None:
        TMOffer.query.filter_by(event_id=event.id).delete()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for o in offers:
            db.session.add(TMOffer(
                event_id=event.id,
                section=o.get("section"),
                row=o.get("row"),
                offer_id=o.get("offer_id"),
                seats=o.get("seats"),
                num_seats=o.get("num_seats"),
                inv_type=o.get("inv_type"),
                price=o.get("price"),
                last_seen_at=now,
            ))

    db.session.commit()
    return jsonify({"ok": True})
