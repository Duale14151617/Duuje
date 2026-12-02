import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("logistics", "0007_stock_lot"),
        ("organization", "0015_remove_stray_draft_structure_change"),
    ]

    operations = [
        migrations.CreateModel(
            name="Stocktake",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=100)),
                ("state", models.CharField(default="open", max_length=10)),
                ("expected_count", models.PositiveIntegerField(default=0)),
                ("started_by_username", models.CharField(max_length=150)),
                ("started_at", models.DateTimeField(auto_now_add=True)),
                ("closed_by_username", models.CharField(blank=True, max_length=150)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("close_note", models.CharField(blank=True, max_length=500)),
                ("result", models.JSONField(blank=True, default=dict)),
                ("version", models.PositiveIntegerField(default=1)),
                ("category", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="logistics.inventorycategory")),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
            ],
            options={"db_table": "logistics_stocktakes", "ordering": ["-started_at"]},
        ),
        migrations.AddIndex(model_name="stocktake", index=models.Index(fields=["org_unit", "state"], name="stocktake_unit_state_idx")),
        migrations.CreateModel(
            name="StocktakeLine",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("expected", models.BooleanField(default=True)),
                ("scanned_at", models.DateTimeField(blank=True, null=True)),
                ("scanned_by_username", models.CharField(blank=True, max_length=150)),
                ("method", models.CharField(blank=True, max_length=6)),
                ("status_at_scan", models.CharField(blank=True, max_length=12)),
                ("asset", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="logistics.asset")),
                ("stocktake", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="logistics.stocktake")),
            ],
            options={"db_table": "logistics_stocktake_lines"},
        ),
        migrations.AddConstraint(model_name="stocktakeline", constraint=models.UniqueConstraint(fields=("stocktake", "asset"), name="stocktake_line_once")),
        migrations.AddIndex(model_name="stocktakeline", index=models.Index(fields=["stocktake", "scanned_at"], name="stocktake_line_scan_idx")),
    ]
