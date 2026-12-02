import uuid

import django.db.models.deletion
from django.db import migrations, models

from apps.core.db_triggers import append_only_trigger


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0014_merge_police_vehicles_group"),
        ("organization", "0015_remove_stray_draft_structure_change"),
    ]

    operations = [
        # ---- wadi and flood warnings
        migrations.CreateModel(
            name="Watercourse",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(blank=True, max_length=100)),
                ("kind", models.CharField(default="wadi", max_length=10)),
                ("points", models.JSONField(default=list)),
                ("buffer_m", models.PositiveIntegerField(default=200)),
                ("min_lat", models.FloatField()),
                ("min_lon", models.FloatField()),
                ("max_lat", models.FloatField()),
                ("max_lon", models.FloatField()),
                ("source", models.CharField(default="manual", max_length=10)),
                ("osm_id", models.CharField(blank=True, max_length=40)),
                ("active", models.BooleanField(default=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "vehicle_watercourses", "ordering": ["name", "created_at"]},
        ),
        migrations.AddIndex(model_name="watercourse", index=models.Index(fields=["active", "min_lat", "max_lat"], name="vehwc_lat_idx")),
        migrations.AddIndex(model_name="watercourse", index=models.Index(fields=["min_lon", "max_lon"], name="vehwc_lon_idx")),
        migrations.CreateModel(
            name="SeasonSetting",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False)),
                ("mode", models.CharField(default="auto", max_length=4)),
                ("rainy_months", models.JSONField(default=list)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("updated_by_username", models.CharField(blank=True, max_length=150)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "vehicle_season_setting"},
        ),
        migrations.CreateModel(
            name="VehicleWadiStatus",
            fields=[
                ("vehicle", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name="wadi_status", serialize=False, to="vehicles.vehicle")),
                ("near", models.BooleanField(default=False)),
                ("distance_m", models.PositiveIntegerField(blank=True, null=True)),
                ("as_of", models.DateTimeField()),
                ("watercourse", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="vehicles.watercourse")),
            ],
            options={"db_table": "vehicle_wadi_status"},
        ),
        migrations.CreateModel(
            name="WadiAlert",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("occurred_at", models.DateTimeField()),
                ("latitude", models.DecimalField(decimal_places=6, max_digits=9)),
                ("longitude", models.DecimalField(decimal_places=6, max_digits=9)),
                ("distance_m", models.PositiveIntegerField()),
                ("position_id", models.UUIDField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("vehicle", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="wadi_alerts", to="vehicles.vehicle")),
                ("watercourse", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="alerts", to="vehicles.watercourse")),
            ],
            options={"db_table": "vehicle_wadi_alerts", "ordering": ["-occurred_at", "-id"]},
        ),
        migrations.AddIndex(model_name="wadialert", index=models.Index(fields=["vehicle", "-occurred_at"], name="veh_wadialert_vehicle_idx")),
        migrations.AddIndex(model_name="wadialert", index=models.Index(fields=["occurred_at"], name="veh_wadialert_time_idx")),
        append_only_trigger("vehicle_wadi_alerts"),
        # ---- convoys
        migrations.CreateModel(
            name="Convoy",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=100)),
                ("state", models.CharField(default="planned", max_length=8)),
                ("max_gap_km", models.DecimalField(decimal_places=2, default=3, max_digits=5)),
                ("max_stop_minutes", models.PositiveSmallIntegerField(default=15)),
                ("max_silence_minutes", models.PositiveSmallIntegerField(default=20)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("version", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("lead_vehicle", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="vehicles.vehicle")),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
            ],
            options={"db_table": "vehicle_convoys", "ordering": ["-created_at"]},
        ),
        migrations.AddIndex(model_name="convoy", index=models.Index(fields=["state", "org_unit"], name="veh_convoy_state_idx")),
        migrations.CreateModel(
            name="ConvoyMember",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("order", models.PositiveSmallIntegerField(default=0)),
                ("joined_at", models.DateTimeField(auto_now_add=True)),
                ("left_at", models.DateTimeField(blank=True, null=True)),
                ("convoy", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="members", to="vehicles.convoy")),
                ("vehicle", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="convoy_memberships", to="vehicles.vehicle")),
            ],
            options={"db_table": "vehicle_convoy_members", "ordering": ["order", "joined_at"]},
        ),
        migrations.AddConstraint(
            model_name="convoymember",
            constraint=models.UniqueConstraint(condition=models.Q(("left_at__isnull", True)), fields=("vehicle",), name="veh_convoy_one_active_per_vehicle"),
        ),
        migrations.AddConstraint(
            model_name="convoymember",
            constraint=models.UniqueConstraint(condition=models.Q(("left_at__isnull", True)), fields=("convoy", "vehicle"), name="veh_convoy_member_once"),
        ),
        migrations.CreateModel(
            name="ConvoyAlert",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("kind", models.CharField(max_length=10)),
                ("opened_at", models.DateTimeField()),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("close_reason", models.CharField(blank=True, max_length=20)),
                ("detail", models.JSONField(blank=True, default=dict)),
                ("convoy", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="alerts", to="vehicles.convoy")),
                ("vehicle", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="convoy_alerts", to="vehicles.vehicle")),
            ],
            options={"db_table": "vehicle_convoy_alerts", "ordering": ["-opened_at"]},
        ),
        migrations.AddIndex(model_name="convoyalert", index=models.Index(fields=["convoy", "closed_at"], name="veh_convoyalert_open_idx")),
        migrations.AddConstraint(
            model_name="convoyalert",
            constraint=models.UniqueConstraint(condition=models.Q(("closed_at__isnull", True)), fields=("convoy", "vehicle", "kind"), name="veh_convoy_one_open_alert"),
        ),
    ]
