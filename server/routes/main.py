from flask import Blueprint, render_template

from ..models import Event

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    total = Event.query.count()
    scraping = Event.query.filter_by(scrape_tickets=True).count()
    return render_template("index.html", total=total, scraping=scraping)
