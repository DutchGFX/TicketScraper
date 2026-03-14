from collections import Counter

from flask import Blueprint, render_template

from ..models import Event

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    total = Event.query.count()
    scraping = Event.query.filter_by(scrape_tickets=True).count()
    statuses = [s or "pending" for s, in Event.query.filter_by(scrape_tickets=True).with_entities(Event.last_scrape_status)]
    status_counts = Counter(statuses)
    return render_template("index.html", total=total, scraping=scraping, status_counts=status_counts)
