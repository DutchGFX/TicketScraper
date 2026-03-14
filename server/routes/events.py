from datetime import datetime

from flask import Blueprint, render_template, redirect, url_for, request, flash

from .. import db
from ..models import Event

events_bp = Blueprint("events", __name__)


@events_bp.route("/")
def index():
    events = Event.query.filter(Event.event_date >= datetime.utcnow()).order_by(Event.scrape_tickets.desc(), Event.event_date.asc()).all()
    return render_template("events/index.html", events=events)


@events_bp.route("/<string:event_id>", methods=["GET", "POST"])
def detail(event_id):
    event = db.get_or_404(Event, event_id)
    if request.method == "POST":
        event.scrape_tickets = "scrape_tickets" in request.form
        db.session.commit()
        flash("Event updated.", "success")
        return redirect(url_for("events.detail", event_id=event_id))
    return render_template("events/detail.html", event=event)
