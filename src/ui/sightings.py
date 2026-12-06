import sqlite3
from contextlib import closing
from datetime import date

from flask import Blueprint, current_app, redirect, render_template, request, url_for

from src.dal.sightings import add_sighting, list_sources, search_sightings

sightings_bp = Blueprint("sightings", __name__, template_folder="templates")
ENTRY_FIELDS = ("date", "source", "whales", "group", "latitude", "longitude")

def form_date(value, label):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f"Enter a valid {label} in YYYY-MM-DD format.")


def coordinates(latitude, longitude):
    if not latitude and not longitude:
        return None, None

    if not latitude or not longitude:
        raise ValueError("Enter both latitude and longitude, or leave both blank.")

    try:
        lat, lon = float(latitude), float(longitude)
    except ValueError:
        raise ValueError("Enter latitude and longitude as decimal numbers.") from None

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(
            "Latitude must be between -90 and 90 and longitude between -180 and 180."
        )
    return lat, lon

@sightings_bp.route("/sightings", methods=["GET", "POST"])
def index():
    code = request.args.get("code", "").strip().upper()
    from_date = request.args.get("from_date", "").strip()
    to_date = request.args.get("to_date", "").strip()
    page = max(1, request.args.get("page", 1, type=int))
    entry = {field: request.form.get(field, "").strip() for field in ENTRY_FIELDS}
    entry_error = search_error = None
    rows, total, last_page = [], 0, 1

    with closing(current_app.config["ORCALINK_OPEN_DB"]()) as db:
        if request.method == "POST":
            try:
                recorded_date = form_date(entry["date"], "sighting date")

                if len(entry["whales"]) > 300 or len(entry["group"]) > 120:
                    raise ValueError(
                        "Use at most 300 characters for whale codes and 120 for the group name."
                    )

                codes = list(dict.fromkeys(entry["whales"].upper().replace(",", " ").split()))
                if not codes and not entry["group"]:
                    raise ValueError("Enter at least one whale code or a reported group.")

                lat, lon = coordinates(entry["latitude"], entry["longitude"])
                add_sighting(
                    db,
                    date=recorded_date,
                    source=entry["source"],
                    whale_codes=codes,
                    group=entry["group"],
                    latitude=lat,
                    longitude=lon,
                )
            except ValueError as error:
                entry_error = str(error)
            except sqlite3.IntegrityError:
                current_app.logger.exception("Could not save sighting")
                entry_error = "Could not save the sighting. Check the details and try again."
            else:
                return redirect(url_for("sightings.index", saved=1), code=303)

        # Keep the results and pagination count on the same SQLite snapshot.
        db.execute("BEGIN")
        try:
            if from_date:
                form_date(from_date, "start date")
            if to_date:
                form_date(to_date, "end date")
            if from_date and to_date and from_date > to_date:
                raise ValueError("The end date must be on or after the start date.")
        except ValueError as error:
            search_error = str(error)
        else:
            rows, total, page, last_page = search_sightings(
                db, code, from_date, to_date, page, 20
            )

        sources = list_sources(db)

    return render_template(
        "sightings.html",
        rows=rows,
        total=total,
        sources=sources,
        code=code,
        from_date=from_date,
        to_date=to_date,
        page=page,
        last_page=last_page,
        entry=entry,
        entry_error=entry_error,
        search_error=search_error,
        saved=request.method == "GET" and request.args.get("saved") == "1",
    ), 400 if entry_error or search_error else 200