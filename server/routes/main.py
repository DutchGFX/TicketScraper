from flask import Blueprint, render_template

from ..models import Event

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    total = Event.query.count()
    return render_template("index.html", total=total)
