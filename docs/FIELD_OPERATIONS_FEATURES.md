# Field operations features (added after v2.0)

Seven additions. None changes an existing feature, role, permission or screen; each adds new tables, endpoints and pages.
**Not run in the authoring environment:** the hand-written migrations, the Django views and the TypeScript pages were never executed or type-checked there. Only the pure-logic modules were run (see Tests). Run `migrate`, the test suite and `npm run build` before relying on any of it.

## 1. Fuel against distance driven
`GET /api/v1/vehicle-insights/fuel-check/?from=&to=` (permission `vehicles.view`, scoped, at most 92 days). Page: Vehicles > Fuel check.
Distance is the largest of GPS trail, completed trips and odometer span. Flags: burns much more than same-category peers (above 1.5x the median, "high" at 2x), above a fixed limit, fuel with no movement, GPS and odometer disagree. A flag is a question, not a finding. Thresholds are in `vehicles/fuelcheck.py` (`DEFAULTS`).

## 2. Payroll integrity flags (needs a policy decision)
Off until the data owners review the rules and confirm the policy items `integrity_checks` (= enabled), `integrity_months` and `integrity_unpaid_leave_types` through the existing `payroll.policy_confirm` step. Rules: paid with no activity, paid but absent throughout, paid while on leave, shared phone, shared payee account.
Permission `payroll.integrity` (HQ-admin reserved; role `payroll_integrity_reviewer`). Flags never hold, change or block a payment and the person is not notified. A reviewer must write a note and mark each flag cleared or referred. Scans and reviews are audited.

## 3. Wadi and flood warnings
Load watercourses once: `python manage.py import_watercourses <file>` (GeoJSON, or Overpass JSON from a query such as `way["waterway"~"stream|wadi|river"]["intermittent"="yes"](bbox);out geom;`). The rainy-season switch (`/wadis/season/set/`, `vehicles.configure`) is automatic by month (default Apr, May, Oct, Nov), or forced on/off. While the season is on, a vehicle position within the buffer (default 200 m) of a watercourse raises one alert and an optional email (kind `wadi`) when it moves from clear to near. Position reports are never blocked. Map: faint dashed overlay always, bold highlight with a toggle. Page: Vehicles > Wadi watch, with a planned-route check.

## 4. SMS fallback
Off unless `SMS_ENABLED=true`. Set `SMS_GATEWAY_TOKEN` (the gateway sends it in `X-SMS-Token` to `POST /api/v1/sms/inbound/`), `SMS_BACKEND` (`none` or `http` with `SMS_HTTP_URL`/`SMS_HTTP_TOKEN`) and `SMS_RETENTION_DAYS`; schedule `python manage.py purge_sms`. Codes: `STR <present> <absent> <on_leave>`, `LEAVE <service no>`, `HELP`.
Only registered phones are answered; others get the same generic reply as a wrong service number. Replies carry counts, leave status and dates only, never names, locations or movements. Limit 20 messages per phone per hour. SMS is not encrypted and counts are not checked against attendance. Admin page: Administration > SMS fallback (permissions `sms.view`, `sms.manage`, given to unit commanders).

## 5. Convoy mode
Create a convoy from vehicles in one unit, start it, end it. While active, each new position (and `python manage.py check_convoys`, also run by the scheduler hook) checks: a vehicle falling behind (gap to its nearest convoy mate over the limit, default 3 km), stopped too long (default 15 min while others move; a halt of half or more of the convoy is exempt), or no position for too long (default 20 min). Alerts open once, close themselves, and email on opening (kind `convoy`).

## 6. Duty roster suggestions
`POST /api/v1/roster/suggest/` (`roster.manage`) proposes shifts; nothing is saved. The Roster tab fills the grid with the proposal so the commander can edit it and press Save. It skips approved leave, rotates nights by fewest recent nights (previous 28 days count), gives rest after nights, reports shortfalls, and notes people whose leave is still pending (they are not skipped).

## 7. QR stocktake
Labels (Logistics > Stocktake > Print labels) carry only an HMAC-signed code, not a serial number or name. A count lists a store's in-stock items; scan labels with the phone camera (browsers that support `BarcodeDetector`) or type the serial number or use a handheld scanner. The result lists found, missing and not-on-list items; closing with missing items requires a note. A count records only; it never edits an item. Look-up shows custody for weapons to those who may see it, and points to the weapons register to issue or return. Restricted categories follow the existing logistics restrictions.

## Tests
Pure-logic tests that run without Django: `apps/vehicles/tests/test_{convoy,fuelcheck,wadi}_logic.py`, `apps/payroll/tests/test_integrity_rules.py`, `apps/leave/tests/test_rostering.py`, `apps/sms/tests/test_sms_commands.py`. They passed in the authoring environment. There are no database or API tests for the new endpoints yet.
