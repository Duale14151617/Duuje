"""Military vehicle registry. One persistent record per Army vehicle, a stable system-generated Vehicle ID, and append-only history.

* The registration plate is an attribute, never the identifier: plates can change, the Vehicle ID cannot.
* Category (Ambulance, Armored truck, Hilux 4x4 ...) is configurable data and is stored apart from make/model.
* Current assignment lives on the Vehicle row (unit, driver, custodian, location, status); every change also writes an
  append-only VehicleEvent holding before/after values, so history is never lost and never mistaken for current ownership.
* Drivers and custodians are existing Personnel rows. Units are existing OrganizationalUnit rows. Nothing is duplicated.
* Counts are never stored: they are derived from these rows (see services.fleet_summary).
"""
import uuid

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.core.appendonly import AppendOnlyError, AppendOnlyModel


class VehicleCategory(models.Model):
    """Configurable category. Seeded with the categories named by the Army; seeding does not assert the Army owns any."""

    class Group(models.TextChoices):
        UTILITY = "utility"
        PERSONNEL_TRANSPORT = "personnel_transport"
        GENERAL_TRANSPORT = "general_transport"
        PROTECTED_TRANSPORT = "protected_transport"
        COMBAT_VEHICLE = "combat_vehicle"
        OTHER = "other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, unique=True)
    name_en = models.CharField(max_length=120)
    name_so = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=100)
    active = models.BooleanField(default=True)
    # Administrative classification used for fleet analytics. A category belongs to exactly one group; HQ can change it.
    group = models.CharField(max_length=24, choices=Group.choices, default=Group.OTHER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_categories"
        ordering = ["sort_order", "code"]


class VehicleStatusType(models.Model):
    """Configurable operational status. The six system statuses are built in (the rules for maintenance and decommissioning refer to
    them) and cannot be renamed away or switched off; HQ can add further statuses and say whether a vehicle in them is available."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=30, unique=True)
    name_en = models.CharField(max_length=120)
    name_so = models.CharField(max_length=120, blank=True)
    available = models.BooleanField(default=True)  # False: counted as "unavailable for normal use"
    is_system = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_status_types"
        ordering = ["sort_order", "code"]


SYSTEM_STATUSES = [  # code, name_en, name_so, available, sort
    ("operational", "Operational", "Shaqeynaya", True, 10), ("under_maintenance", "Under maintenance", "Dayactir hoostiisa", False, 20),
    ("under_repair", "Under repair", "Hagaajin hoostiisa", False, 30), ("out_of_service", "Out of service", "Shaqada ka baxay", False, 40),
    ("awaiting_inspection", "Awaiting inspection", "Hubin sugaya", False, 50), ("decommissioned", "Decommissioned", "Laga saaray adeegga", False, 90),
]


class VehicleCounter(models.Model):
    """Single row that hands out Vehicle ID numbers (locked with SELECT ... FOR UPDATE), so IDs are never reused or duplicated."""

    name = models.CharField(max_length=20, primary_key=True)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "vehicle_counters"


class Vehicle(models.Model):
    class Status(models.TextChoices):
        OPERATIONAL = "operational"
        UNDER_MAINTENANCE = "under_maintenance"
        UNDER_REPAIR = "under_repair"
        OUT_OF_SERVICE = "out_of_service"
        AWAITING_INSPECTION = "awaiting_inspection"
        DECOMMISSIONED = "decommissioned"

    class Condition(models.TextChoices):
        GOOD = "good"
        FAIR = "fair"
        POOR = "poor"
        UNSERVICEABLE = "unserviceable"
        UNKNOWN = "unknown"

    class PlateStatus(models.TextChoices):
        REGISTERED = "registered"
        NONE = "none"          # explicitly: this vehicle carries no plate
        UNKNOWN = "unknown"    # not yet established; never filled with an invented value

    class Ownership(models.TextChoices):
        STATE = "state"      # state property: plate starts with GD
        PRIVATE = "private"  # private vehicle: plate starts with PL

    UNAVAILABLE = ("under_maintenance", "under_repair", "out_of_service", "awaiting_inspection", "decommissioned")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle_id = models.CharField(max_length=20, unique=True, editable=False)
    plate = models.CharField(max_length=32, blank=True)
    plate_key = models.CharField(max_length=32, null=True, blank=True, editable=False)  # upper-case, no spaces/dashes
    plate_status = models.CharField(max_length=12, choices=PlateStatus.choices, default=PlateStatus.UNKNOWN)
    # State property (GD plates) or private (PL plates). A registered plate must carry the prefix of its ownership.
    ownership = models.CharField(max_length=10, choices=Ownership.choices, default=Ownership.STATE)
    category = models.ForeignKey(VehicleCategory, on_delete=models.PROTECT, related_name="vehicles")
    # Optional pointer to the Equipment Reference Catalogue entry this vehicle is an example of. Reference data only.
    reference_model = models.ForeignKey("equipment.EquipmentItem", null=True, blank=True, on_delete=models.PROTECT, related_name="vehicles")
    vehicle_type = models.CharField(max_length=60, blank=True)
    make = models.CharField(max_length=60, blank=True)
    model = models.CharField(max_length=60, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    org_unit = models.ForeignKey("organization.OrganizationalUnit", on_delete=models.PROTECT, related_name="vehicles")
    driver = models.ForeignKey("personnel.Personnel", null=True, blank=True, on_delete=models.PROTECT, related_name="driven_vehicles")
    custodian = models.ForeignKey("personnel.Personnel", null=True, blank=True, on_delete=models.PROTECT, related_name="vehicles_in_custody")
    location = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=30, default=Status.OPERATIONAL)  # a VehicleStatusType.code, validated by the services
    condition = models.CharField(max_length=14, choices=Condition.choices, default=Condition.UNKNOWN)
    acquired_on = models.DateField(null=True, blank=True)
    acquisition_ref = models.CharField(max_length=150, blank=True)
    notes = models.CharField(max_length=1000, blank=True)
    # Controlled disposal: proposed by one user (vehicles.dispose), approved by a different one (vehicles.approve).
    disposal_requested_at = models.DateTimeField(null=True, blank=True)
    disposal_requested_by = models.CharField(max_length=150, blank=True)
    disposal_reason = models.CharField(max_length=300, blank=True)
    disposal_authority_ref = models.CharField(max_length=150, blank=True)
    decommissioned_at = models.DateTimeField(null=True, blank=True)
    decommissioned_by = models.CharField(max_length=150, blank=True)
    legacy_asset = models.OneToOneField("logistics.Asset", null=True, blank=True, on_delete=models.SET_NULL, related_name="vehicle_record")
    created_by_username = models.CharField(max_length=150, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicles"
        ordering = ["vehicle_id"]
        indexes = [models.Index(fields=["org_unit", "status"], name="vehicle_unit_status_idx"),
                   models.Index(fields=["category"], name="vehicle_category_idx"),
                   models.Index(fields=["ownership"], name="vehicle_ownership_idx")]
        constraints = [
            models.UniqueConstraint(fields=["plate_key"], condition=Q(plate_key__isnull=False), name="vehicle_unique_plate"),
            # One driver drives one vehicle at a time; a vehicle row never double-books a person.
            models.UniqueConstraint(fields=["driver"], condition=Q(driver__isnull=False), name="vehicle_one_vehicle_per_driver"),
            models.CheckConstraint(condition=Q(status="decommissioned", decommissioned_at__isnull=False) | ~Q(status="decommissioned"),
                                   name="vehicle_decommission_dated"),
            models.CheckConstraint(condition=Q(plate_status="registered", plate_key__isnull=False) | ~Q(plate_status="registered"),
                                   name="vehicle_registered_has_plate"),
        ]

    def delete(self, *args, **kwargs):  # history is kept: decommission instead of deleting (PostgreSQL also refuses it)
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")



class VehicleEvent(AppendOnlyModel):
    class Kind(models.TextChoices):
        REGISTERED = "registered"
        UPDATED = "updated"
        UNIT_TRANSFER = "unit_transfer"
        DRIVER_CHANGE = "driver_change"
        CUSTODIAN_CHANGE = "custodian_change"
        STATUS_CHANGE = "status_change"
        LOCATION_CHANGE = "location_change"
        MAINTENANCE = "maintenance"
        DISPOSAL_PROPOSED = "disposal_proposed"
        DISPOSAL_REJECTED = "disposal_rejected"
        DECOMMISSIONED = "decommissioned"
        DOCUMENT = "document"
        SPECIFICATION = "specification"
        ARMAMENT = "armament"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    before = models.JSONField(default=dict, blank=True)
    after = models.JSONField(default=dict, blank=True)
    reason = models.CharField(max_length=300, blank=True)
    authority_ref = models.CharField(max_length=150, blank=True)  # order / handover note / approval reference
    effective_date = models.DateField(null=True, blank=True)
    actor_id = models.UUIDField(null=True, blank=True)
    actor_username = models.CharField(max_length=150, blank=True)
    correlation_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_events"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["vehicle", "kind", "-created_at"], name="vehevent_vehicle_kind_idx")]


class MaintenanceRecord(models.Model):
    class Kind(models.TextChoices):
        SERVICE = "service"
        REPAIR = "repair"
        INSPECTION = "inspection"

    class State(models.TextChoices):
        OPEN = "open"
        COMPLETED = "completed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="maintenance")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    performed_on = models.DateField()
    reported_issue = models.CharField(max_length=500, blank=True)
    work_performed = models.CharField(max_length=1000, blank=True)
    workshop = models.CharField(max_length=150, blank=True)
    next_due_date = models.DateField(null=True, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)  # visible only with vehicles.cost
    currency = models.CharField(max_length=3, blank=True)
    reference = models.CharField(max_length=150, blank=True)  # service report / receipt number
    created_by_username = models.CharField(max_length=150, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_maintenance"
        ordering = ["-performed_on", "-created_at"]
        indexes = [models.Index(fields=["vehicle", "next_due_date"], name="vehmaint_due_idx")]
        constraints = [models.CheckConstraint(condition=Q(cost__isnull=True) | Q(cost__gte=0), name="vehmaint_cost_nonneg")]

    def delete(self, *args, **kwargs):  # history is kept: decommission instead of deleting (PostgreSQL also refuses it)
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")



class VehicleDocument(models.Model):
    """Registration papers, service reports, receipts. Bytes encrypted at rest; withdrawn, never deleted."""

    class Category(models.TextChoices):
        REGISTRATION = "registration"
        SERVICE_REPORT = "service_report"
        RECEIPT = "receipt"
        HANDOVER = "handover"
        INSPECTION = "inspection"
        PHOTOGRAPH = "photograph"  # images only; shown as the vehicle's photographs, not among the supporting documents
        OTHER = "other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="documents")
    maintenance = models.ForeignKey(MaintenanceRecord, null=True, blank=True, on_delete=models.PROTECT, related_name="documents")
    category = models.CharField(max_length=16, choices=Category.choices)
    title = models.CharField(max_length=150)
    content_enc = models.BinaryField()
    content_type = models.CharField(max_length=40)
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by_username = models.CharField(max_length=150, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    withdrawn_by_username = models.CharField(max_length=150, blank=True)
    withdrawn_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "vehicle_documents"
        ordering = ["-uploaded_at"]

    def delete(self, *args, **kwargs):  # history is kept: decommission instead of deleting (PostgreSQL also refuses it)
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")



class VehicleSpecification(models.Model):
    """Facts about this particular vehicle (engine no., chassis no., colour, fitted equipment ...). The list is replaced in one audited step."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="specs")
    name = models.CharField(max_length=60)
    value = models.CharField(max_length=200)
    unit = models.CharField(max_length=20, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        db_table = "vehicle_specs"
        ordering = ["sort_order", "name"]


class VehicleArmament(models.Model):
    """A weapon mounted on, or built into, a vehicle. It points at a catalogue entry (what it is) and, optionally, at the weapon-register
    asset (which serial). The weapon register stays the only record of who holds a weapon; this row never changes it. Removed, never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="armament")
    reference_item = models.ForeignKey("equipment.EquipmentItem", on_delete=models.PROTECT, related_name="mounts")
    asset = models.ForeignKey("logistics.Asset", null=True, blank=True, on_delete=models.PROTECT, related_name="vehicle_mounts")
    mount_position = models.CharField(max_length=80, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    added_by_username = models.CharField(max_length=150, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by_username = models.CharField(max_length=150, blank=True)
    removed_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "vehicle_armament"
        ordering = ["added_at"]
        constraints = [models.UniqueConstraint(fields=["asset"], condition=Q(asset__isnull=False, removed_at__isnull=True), name="vehicle_armament_asset_one_mount")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")


class VehicleTrip(models.Model):
    """Trip log: one row per journey (who drove, where, why, odometer out and in). Voided, never deleted. One open trip per vehicle."""

    class State(models.TextChoices):
        OPEN = "open"
        COMPLETED = "completed"
        VOID = "void"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="trips")
    driver = models.ForeignKey("personnel.Personnel", null=True, blank=True, on_delete=models.PROTECT, related_name="vehicle_trips")
    purpose = models.CharField(max_length=200)
    origin = models.CharField(max_length=150, blank=True)
    destination = models.CharField(max_length=150, blank=True)
    authority_ref = models.CharField(max_length=150, blank=True)  # movement order / trip authorisation number
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    start_odometer = models.PositiveIntegerField()
    end_odometer = models.PositiveIntegerField(null=True, blank=True)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    notes = models.CharField(max_length=500, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    ended_by_username = models.CharField(max_length=150, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by_username = models.CharField(max_length=150, blank=True)
    voided_reason = models.CharField(max_length=300, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_trips"
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["vehicle", "-started_at"], name="vehtrip_vehicle_idx")]
        constraints = [
            models.UniqueConstraint(fields=["vehicle"], condition=Q(state="open"), name="vehtrip_one_open_per_vehicle"),
            models.CheckConstraint(condition=Q(end_odometer__isnull=True) | Q(end_odometer__gte=models.F("start_odometer")), name="vehtrip_odometer_order"),
        ]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")


class FuelEntry(models.Model):
    """Fuel log: one row per refuelling. Cost is visible only with vehicles.cost. Voided, never deleted."""

    class FuelType(models.TextChoices):
        DIESEL = "diesel"
        PETROL = "petrol"
        OTHER = "other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="fuel_entries")
    driver = models.ForeignKey("personnel.Personnel", null=True, blank=True, on_delete=models.PROTECT, related_name="vehicle_fuel_entries")
    filled_on = models.DateField()
    fuel_type = models.CharField(max_length=8, choices=FuelType.choices, default=FuelType.DIESEL)
    litres = models.DecimalField(max_digits=8, decimal_places=2)
    odometer = models.PositiveIntegerField()
    full_tank = models.BooleanField(default=True)
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)
    station = models.CharField(max_length=150, blank=True)
    receipt_ref = models.CharField(max_length=150, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by_username = models.CharField(max_length=150, blank=True)
    voided_reason = models.CharField(max_length=300, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_fuel"
        ordering = ["-filled_on", "-created_at"]
        indexes = [models.Index(fields=["vehicle", "-filled_on"], name="vehfuel_vehicle_idx")]
        constraints = [models.CheckConstraint(condition=Q(litres__gt=0), name="vehfuel_litres_positive"),
                       models.CheckConstraint(condition=Q(cost__isnull=True) | Q(cost__gte=0), name="vehfuel_cost_nonneg")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")


class VehiclePosition(models.Model):
    """Reported position of a vehicle: typed in by an officer, or sent from a phone's location (no tracker hardware, no outside service).
    Voided with a reason, never deleted. The newest non-void row is the vehicle's last known position."""

    class Source(models.TextChoices):
        MANUAL = "manual", "Typed in"
        PHONE = "phone", "Phone location"
        TRACKER = "tracker", "Vehicle tracker"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="positions")
    trip = models.ForeignKey(VehicleTrip, null=True, blank=True, on_delete=models.PROTECT, related_name="positions")
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    place = models.CharField(max_length=150, blank=True)  # a place name for typed-in reports ("Garowe, east checkpoint")
    source = models.CharField(max_length=8, choices=Source.choices, default=Source.MANUAL)
    recorded_at = models.DateTimeField()  # when the vehicle was there
    note = models.CharField(max_length=200, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by_username = models.CharField(max_length=150, blank=True)
    voided_reason = models.CharField(max_length=300, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_positions"
        ordering = ["-recorded_at"]
        indexes = [models.Index(fields=["vehicle", "-recorded_at"], name="vehpos_vehicle_idx")]
        constraints = [models.CheckConstraint(condition=Q(latitude__gte=-90) & Q(latitude__lte=90) & Q(longitude__gte=-180) & Q(longitude__lte=180),
                                              name="vehpos_valid_coordinates")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")


class VehiclePositionArchive(models.Model):
    """Ledger of position archives: one row per signed archive file made by `archive_positions`. The ledger is what lets the database
    allow `purge_positions` to delete rows: a position can only be deleted while a row here says it was archived and verified.
    Rows are never deleted; a purge only closes the batch."""

    class Status(models.TextChoices):
        ARCHIVED = "archived", "Archived"
        PURGED = "purged", "Purged"
        ABANDONED = "abandoned", "Abandoned"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)  # the batch id written inside the archive
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.CharField(max_length=150)
    cutoff = models.DateTimeField()
    range_start = models.DateTimeField()
    range_end = models.DateTimeField()
    row_count = models.PositiveIntegerField()
    file_name = models.CharField(max_length=255)
    data_sha256 = models.CharField(max_length=64)
    signature = models.CharField(max_length=128)
    key_fingerprint = models.CharField(max_length=16)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ARCHIVED)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.CharField(max_length=150, blank=True)
    purged_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "vehicle_position_archives"
        ordering = ["-created_at"]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Archive ledger rows cannot be deleted.")


class Geofence(models.Model):
    """A zone (a base, a restricted area): a circle, or a polygon drawn on the map. When a vehicle's reported position crosses its edge
    the system records an event. For a polygon, latitude/longitude hold its centre and radius_m the distance from the centre to its
    farthest corner (used to judge whether a fix is accurate enough); `points` holds the corners. Fences are switched off, never
    deleted: past events point at them."""

    class Shape(models.TextChoices):
        CIRCLE = "circle", "Circle"
        POLYGON = "polygon", "Polygon"

    class AlertOn(models.TextChoices):
        ENTER = "enter", "Entering"
        EXIT = "exit", "Leaving"
        BOTH = "both", "Entering and leaving"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    radius_m = models.PositiveIntegerField()
    shape = models.CharField(max_length=7, choices=Shape.choices, default=Shape.CIRCLE)
    points = models.JSONField(default=list, blank=True)  # polygon corners as [[lat, lon], ...] (empty for a circle)
    alert_on = models.CharField(max_length=5, choices=AlertOn.choices, default=AlertOn.BOTH)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_geofences"
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="vehicle_geofence_name_ci_unique")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Geofences are switched off, not deleted.")


class GeofenceState(models.Model):
    """Whether a vehicle was last seen inside a fence. The first sighting only sets this (no event); later crossings make events."""
    geofence = models.ForeignKey(Geofence, on_delete=models.PROTECT, related_name="states")
    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, related_name="geofence_states")
    inside = models.BooleanField()
    as_of = models.DateTimeField()  # recorded_at of the fix this is based on

    class Meta:
        db_table = "vehicle_geofence_states"
        constraints = [models.UniqueConstraint(fields=["geofence", "vehicle"], name="vehicle_geofence_state_unique")]


class GeofenceEvent(models.Model):
    """One crossing. Append-only. Holds its own copy of the place and time, and the position's id as plain text, so that retiring old
    positions (see docs/POSITION_ARCHIVE.md) never has to touch the events."""

    class Kind(models.TextChoices):
        ENTER = "enter", "Entered"
        EXIT = "exit", "Left"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    geofence = models.ForeignKey(Geofence, on_delete=models.PROTECT, related_name="events")
    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, related_name="geofence_events")
    kind = models.CharField(max_length=5, choices=Kind.choices)
    occurred_at = models.DateTimeField()
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    position_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_geofence_events"
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["vehicle", "-occurred_at"], name="veh_gfevent_vehicle_idx"),
                   models.Index(fields=["occurred_at"], name="veh_gfevent_time_idx")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Geofence events cannot be deleted.")


class VehicleTracker(models.Model):
    """A GPS tracker fitted to a vehicle that sends positions on its own (for example through a Traccar server forwarding to the
    tracker feed). Only a hash of its key is kept; the key is shown once when the tracker is linked. Switched off, never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="trackers")
    device_ref = models.CharField(max_length=60)  # the device id the tracker or Traccar sends (IMEI or Traccar identifier)
    key_prefix = models.CharField(max_length=8, unique=True, editable=False)
    key_hash = models.CharField(max_length=64, editable=False)  # SHA-256 of the full key (256-bit random secret)
    active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    switched_off_at = models.DateTimeField(null=True, blank=True)
    switched_off_by_username = models.CharField(max_length=150, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_trackers"
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["device_ref"], condition=Q(active=True), name="vehtracker_one_active_per_device")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Vehicle register rows cannot be deleted.")


class Watercourse(models.Model):
    """A wadi or seasonal stream as a line on the map, with a warning distance around it. Loaded from map data (`import_watercourses`) or
    drawn by headquarters. In the rainy season a vehicle reported within `buffer_m` of the line raises a flood warning. The bounding box
    is kept so that a position only has to be compared with lines that could be near it. Switched off, never deleted: past warnings point at it."""

    KINDS = ("wadi", "stream", "river", "other")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, blank=True)
    kind = models.CharField(max_length=10, default="wadi")
    points = models.JSONField(default=list)  # [[lat, lon], ...], at least two points
    buffer_m = models.PositiveIntegerField(default=200)
    min_lat = models.FloatField()
    min_lon = models.FloatField()
    max_lat = models.FloatField()
    max_lon = models.FloatField()
    source = models.CharField(max_length=10, default="manual")  # "osm" (imported) or "manual"
    osm_id = models.CharField(max_length=40, blank=True)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_watercourses"
        ordering = ["name", "created_at"]
        indexes = [models.Index(fields=["active", "min_lat", "max_lat"], name="vehwc_lat_idx"), models.Index(fields=["min_lon", "max_lon"], name="vehwc_lon_idx")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Watercourses are switched off, not deleted.")


class SeasonSetting(models.Model):
    """The single row that says whether flood warnings are on: `auto` follows the calendar months in `rainy_months`, `on` and `off` override it.
    Changed by headquarters (vehicles.configure); every change is audited."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    mode = models.CharField(max_length=4, default="auto")
    rainy_months = models.JSONField(default=list)
    note = models.CharField(max_length=300, blank=True)
    updated_by_username = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_season_setting"


class VehicleWadiStatus(models.Model):
    """Whether a vehicle was last reported near a watercourse. A warning is made only when it changes from clear to near."""

    vehicle = models.OneToOneField(Vehicle, primary_key=True, on_delete=models.PROTECT, related_name="wadi_status")
    near = models.BooleanField(default=False)
    watercourse = models.ForeignKey(Watercourse, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    distance_m = models.PositiveIntegerField(null=True, blank=True)
    as_of = models.DateTimeField()

    class Meta:
        db_table = "vehicle_wadi_status"


class WadiAlert(AppendOnlyModel):
    """One warning: a vehicle reported near a watercourse during the rainy season. Append-only; keeps its own copy of the place and time."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="wadi_alerts")
    watercourse = models.ForeignKey(Watercourse, on_delete=models.PROTECT, related_name="alerts")
    occurred_at = models.DateTimeField()
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    distance_m = models.PositiveIntegerField()
    position_id = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "vehicle_wadi_alerts"
        ordering = ["-occurred_at", "-id"]
        indexes = [models.Index(fields=["vehicle", "-occurred_at"], name="veh_wadialert_vehicle_idx"), models.Index(fields=["occurred_at"], name="veh_wadialert_time_idx")]


class Convoy(models.Model):
    """A group of vehicles moving together. While it is active the system watches its members: one that falls behind the others, one that
    stays stopped while the others keep moving, and one that stops reporting. Members come from the vehicle register; positions come from the
    position reports that already exist. It changes nothing about the vehicles themselves."""

    STATES = ("planned", "active", "ended")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    org_unit = models.ForeignKey("organization.OrganizationalUnit", on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=8, default="planned")
    lead_vehicle = models.ForeignKey(Vehicle, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    max_gap_km = models.DecimalField(max_digits=5, decimal_places=2, default=3)        # a member this far from every other member has fallen behind
    max_stop_minutes = models.PositiveSmallIntegerField(default=15)                    # stopped this long while the others moved
    max_silence_minutes = models.PositiveSmallIntegerField(default=20)                 # no position for this long
    note = models.CharField(max_length=300, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_convoys"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["state", "org_unit"], name="veh_convoy_state_idx")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Convoys are ended, not deleted.")


class ConvoyMember(models.Model):
    """A vehicle in a convoy. Leaving sets `left_at`; the row stays. A vehicle can be in only one convoy at a time."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    convoy = models.ForeignKey(Convoy, on_delete=models.PROTECT, related_name="members")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="convoy_memberships")
    order = models.PositiveSmallIntegerField(default=0)
    joined_at = models.DateTimeField(auto_now_add=True)
    left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "vehicle_convoy_members"
        ordering = ["order", "joined_at"]
        constraints = [models.UniqueConstraint(fields=["vehicle"], condition=Q(left_at__isnull=True), name="veh_convoy_one_active_per_vehicle"),
                       models.UniqueConstraint(fields=["convoy", "vehicle"], condition=Q(left_at__isnull=True), name="veh_convoy_member_once")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Convoy members leave, they are not deleted.")


class ConvoyAlert(models.Model):
    """A problem in a convoy: `straggler`, `stopped` or `silent`. Opened when the condition starts, closed when it clears (or the
    convoy ends). At most one open alert per convoy, vehicle and kind."""

    KINDS = ("straggler", "stopped", "silent")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    convoy = models.ForeignKey(Convoy, on_delete=models.PROTECT, related_name="alerts")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="convoy_alerts")
    kind = models.CharField(max_length=10)
    opened_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=20, blank=True)  # "cleared", "ended" or "left"
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "vehicle_convoy_alerts"
        ordering = ["-opened_at"]
        indexes = [models.Index(fields=["convoy", "closed_at"], name="veh_convoyalert_open_idx")]
        constraints = [models.UniqueConstraint(fields=["convoy", "vehicle", "kind"], condition=Q(closed_at__isnull=True), name="veh_convoy_one_open_alert")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Convoy alerts are closed, not deleted.")


class ServiceInterval(models.Model):
    """How often vehicles of one category are due for their regular service, by distance and by time. Policy, so it is data set by
    headquarters (vehicles.configure) and nothing is seeded: the intervals are the institution's to decide. A category with no row
    uses the shared defaults. 0 means "do not judge by this". Changes are audited."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.OneToOneField(VehicleCategory, on_delete=models.CASCADE, related_name="service_interval")
    every_km = models.PositiveIntegerField(default=0)
    every_months = models.PositiveSmallIntegerField(default=0)
    updated_by_username = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_service_intervals"
        constraints = [
            models.CheckConstraint(condition=Q(every_km__lte=200000), name="vehservint_km_range"),
            models.CheckConstraint(condition=Q(every_months__lte=60), name="vehservint_months_range"),
        ]


class DriverAuthorisation(models.Model):
    """Permission for one person to drive one vehicle category, until a date. A record somebody entered, never assumed: a driver with no
    row for a category is shown as "missing". One live row per person and category; renewing edits it (the audit log keeps each change),
    and revoking closes it with a reason. Nothing here blocks an assignment; it only flags one for a person to look at."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    personnel = models.ForeignKey("personnel.Personnel", on_delete=models.PROTECT, related_name="driver_authorisations")
    category = models.ForeignKey(VehicleCategory, on_delete=models.PROTECT, related_name="+")
    licence_ref = models.CharField(max_length=60, blank=True)
    issued_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=300, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_driver_authorisations"
        ordering = ["personnel_id", "category_id"]
        constraints = [
            models.UniqueConstraint(fields=["personnel", "category"], condition=Q(revoked_at__isnull=True), name="driverauth_one_live"),
            models.CheckConstraint(condition=Q(expires_on__isnull=True) | Q(issued_on__isnull=True) | Q(expires_on__gte=models.F("issued_on")),
                                   name="driverauth_dates_ordered"),
        ]


class VehicleIncident(models.Model):
    """An accident, breakdown or damage report against a vehicle (and, if known, the driver). Never deleted; moves reported -> assessed -> closed.

    `client_id` is made by the device that took the report, so a report sent twice after a dropped connection is stored once.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client_id = models.UUIDField(unique=True)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="incidents")
    driver = models.ForeignKey("personnel.Personnel", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()
    kind = models.CharField(max_length=10)
    severity = models.CharField(max_length=10)
    description = models.CharField(max_length=1000)
    location = models.CharField(max_length=200, blank=True)
    injuries = models.BooleanField(default=False)
    status = models.CharField(max_length=10, default="reported")
    maintenance = models.ForeignKey(MaintenanceRecord, null=True, blank=True, on_delete=models.PROTECT, related_name="incidents")
    reported_by_username = models.CharField(max_length=150, blank=True)
    assessed_by_username = models.CharField(max_length=150, blank=True)
    assessed_note = models.CharField(max_length=1000, blank=True)
    assessed_at = models.DateTimeField(null=True, blank=True)
    closed_by_username = models.CharField(max_length=150, blank=True)
    closed_note = models.CharField(max_length=1000, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "vehicle_incidents"
        ordering = ["-occurred_at", "-created_at"]
        indexes = [models.Index(fields=["vehicle", "-occurred_at"], name="vehinc_vehicle_idx"),
                   models.Index(fields=["status", "-occurred_at"], name="vehinc_status_idx")]

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Incident reports cannot be deleted.")
