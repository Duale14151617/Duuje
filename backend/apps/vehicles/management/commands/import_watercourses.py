"""Load wadis and seasonal streams as lines the flood warnings can use.

    python manage.py import_watercourses wadis.geojson [--all-waterways] [--buffer 200] [--replace-osm] [--dry-run]

The file is either GeoJSON (LineString / MultiLineString features) or the JSON answer of an Overpass query with `out geom;`, for example:

    [out:json][timeout:240];
    (way["waterway"]["intermittent"="yes"](6.5,46.2,13.7,51.7);
     way["waterway"="wadi"](6.5,46.2,13.7,51.7););
    out geom;

By default only seasonal lines are kept (`intermittent=yes` or `waterway=wadi`); --all-waterways keeps every waterway. Lines loaded before from
the same source (osm_id) are updated, not duplicated. --replace-osm switches off imported lines that are not in this file. Hand-drawn lines
are never touched. Nothing is deleted.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.vehicles import geo, wadi_logic as wl
from apps.vehicles.models import Watercourse


class Command(BaseCommand):
    help = "Import wadi / seasonal stream lines from a GeoJSON or Overpass JSON file."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--all-waterways", action="store_true", help="keep every waterway, not only seasonal ones")
        parser.add_argument("--buffer", type=int, default=wl.DEFAULT_BUFFER_M, help="warning distance in metres for new lines")
        parser.add_argument("--replace-osm", action="store_true", help="switch off imported lines that are not in this file")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **o):
        lo, hi = wl.BUFFER_RANGE
        if not lo <= o["buffer"] <= hi:
            raise CommandError(f"--buffer must be {lo} to {hi} metres")
        try:
            with open(o["path"], encoding="utf-8") as fh:
                data = json.load(fh)
            lines = wl.parse_map_file(data, only_seasonal=not o["all_waterways"])
        except (OSError, ValueError) as e:
            raise CommandError(str(e))
        created = updated = 0
        seen = set()
        with transaction.atomic():
            existing = {w.osm_id: w for w in Watercourse.objects.filter(source="osm").exclude(osm_id="")}
            for ln in lines:
                pts = wl.thin(ln["points"], 400)
                la0, lo0, la1, lo1 = geo.bbox(pts)
                fields = {"name": ln["name"], "kind": ln["kind"], "points": pts, "min_lat": la0, "min_lon": lo0, "max_lat": la1, "max_lon": lo1}
                row = existing.get(ln["osm_id"]) if ln["osm_id"] else None
                if ln["osm_id"]:
                    seen.add(ln["osm_id"])
                if row is not None:
                    if not o["dry_run"]:
                        for k, v in fields.items():
                            setattr(row, k, v)
                        row.active = True
                        row.version += 1
                        row.save()
                    updated += 1
                else:
                    if not o["dry_run"]:
                        Watercourse.objects.create(source="osm", osm_id=ln["osm_id"], buffer_m=o["buffer"], created_by_username="import", **fields)
                    created += 1
            off = 0
            if o["replace_osm"]:
                stale = [w for k, w in existing.items() if k not in seen and w.active]
                off = len(stale)
                if not o["dry_run"]:
                    for w in stale:
                        w.active = False
                        w.version += 1
                        w.save()
            if o["dry_run"]:
                transaction.set_rollback(True)
        self.stdout.write(f"{'Would create' if o['dry_run'] else 'Created'} {created}, updated {updated}, switched off {off} (lines read: {len(lines)}).")
