from flask import Blueprint, jsonify

from .. import db
from ..models import Event

api_bp = Blueprint("api", __name__)


@api_bp.route("/events")
def events():
    events = Event.query.order_by(Event.event_date.asc()).all()
    return jsonify([e.to_dict() for e in events])


@api_bp.route("/events/<string:event_id>")
def event(event_id):
    return jsonify(db.get_or_404(Event, event_id).to_dict())
