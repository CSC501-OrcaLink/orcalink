from uuid import uuid4

def search_sightings(db, whale, from_date, to_date, page, per_page):
    filters = []
    values = []

    if whale:
        filters.append("""
            s.Id IN (
                SELECT i.SightingId
                FROM IndividualObservation i
                JOIN Whale w ON w.Id = i.WhaleId
                WHERE w.WhaleCode = ?
            )
        """)
        values.append(whale)

    if from_date:
        filters.append("s.SightingDate >= ?")
        values.append(from_date)

    if to_date:
        filters.append("s.SightingDate <= ?")
        values.append(to_date)

    where = " WHERE " + " AND ".join(filters) if filters else ""
    total = db.execute(
        "SELECT COUNT(*) FROM Sighting s" + where, values
    ).fetchone()[0]
    last_page = max(1, (total + per_page - 1) // per_page)
    page = min(page, last_page)

    rows = db.execute("""
        SELECT s.Id, s.SightingDate, s.SightingTime, s.TimeZone, s.IsShifted,
            ds.Name AS Source,
            l.Latitude, l.Longitude, l.AlternateLatitude, l.AlternateLongitude,
            l.FishArea, l.Quadrant, l.DryadXKm, l.DryadYKm
        FROM Sighting s
        JOIN DataSource ds ON ds.Id = s.DataSourceId
        LEFT JOIN Location l ON l.Id = s.LocationId
    """ + where + " ORDER BY s.Id DESC LIMIT ? OFFSET ?",
        (*values, per_page, (page - 1) * per_page)
    ).fetchall()

    if not rows:
        return [], total, page, last_page

    by_id = {row["Id"]: dict(row, whales=[], groups=[]) for row in rows}
    markers = ", ".join("?" for _ in by_id)

    for row in db.execute(f"""
        SELECT DISTINCT i.SightingId, w.WhaleCode
        FROM IndividualObservation i
        JOIN Whale w ON w.Id = i.WhaleId
        WHERE i.SightingId IN ({markers})
        ORDER BY w.WhaleCode
    """, tuple(by_id)):
        by_id[row["SightingId"]]["whales"].append(row["WhaleCode"])

    for row in db.execute(f"""
        SELECT DISTINCT SightingId, COALESCE(ReportedGroup, LikelyGroup) AS GroupLabel
        FROM GroupObservation
        WHERE SightingId IN ({markers})
          AND COALESCE(ReportedGroup, LikelyGroup) IS NOT NULL
        ORDER BY GroupLabel
    """, tuple(by_id)):
        by_id[row["SightingId"]]["groups"].append(row["GroupLabel"])

    return list(by_id.values()), total, page, last_page


def list_sources(db):
    return db.execute(
        "SELECT Id, Name FROM DataSource ORDER BY Name"
    ).fetchall()


def add_sighting(db, *, date, source, whale_codes, group, latitude, longitude):
    with db:
        if source == "manual":
            db.execute("""
                INSERT INTO DataSource (Name) VALUES ('Manual entry')
                ON CONFLICT(Name) DO NOTHING
            """)
            source_id = db.execute(
                "SELECT Id FROM DataSource WHERE Name = 'Manual entry'"
            ).fetchone()[0]
        else:
            selected = db.execute(
                "SELECT Id FROM DataSource WHERE Id = ?", (source,)
            ).fetchone()
            if selected is None:
                raise ValueError("Select a valid data source.")
            source_id = selected["Id"]

        whales = []
        if whale_codes:
            markers = ", ".join("?" for _ in whale_codes)
            whales = db.execute(
                f"SELECT Id, WhaleCode FROM Whale WHERE WhaleCode IN ({markers})",
                whale_codes,
            ).fetchall()
            found = {whale["WhaleCode"] for whale in whales}
            missing = [code for code in whale_codes if code not in found]
            if missing:
                raise ValueError("Unknown whale code(s): " + ", ".join(missing))

        location_id = None
        if latitude is not None:
            location_id = db.execute(
                "INSERT INTO Location (Latitude, Longitude) VALUES (?, ?)",
                (latitude, longitude),
            ).lastrowid

        record_id = f"manual-{uuid4().hex}"
        sighting_id = db.execute("""
            INSERT INTO Sighting (
                SightingKey, DataSourceId, SourceRecordId, SightingDate, LocationId
            )
            VALUES (?, ?, ?, ?, ?)
        """, (record_id, source_id, record_id, date, location_id)).lastrowid

        db.executemany("""
            INSERT INTO IndividualObservation (
                SightingId, WhaleId, OriginalWhaleLabel, IdentificationBasis, SourceRecordId
            )
            VALUES (?, ?, ?, 'manual_entry', ?)
        """, [
            (sighting_id, whale["Id"], whale["WhaleCode"], f"{record_id}-{whale['Id']}")
            for whale in whales
        ])

        if group:
            db.execute("""
                INSERT INTO GroupObservation (SightingId, ReportedGroup, IdentificationLevel)
                VALUES (?, ?, 'group')
            """, (sighting_id, group))