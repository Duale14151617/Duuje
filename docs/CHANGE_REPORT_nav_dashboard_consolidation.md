# Navigation and dashboard consolidation

Frontend only. No route, API call, permission check or data binding was removed.

## Sidebar (one entry per hub, tabs inside)
| Sidebar entry | Tabs (each keeps its own route and permission) |
|---|---|
| Units overview | Units overview `/units` · Hierarchy / Organization `/organization` · Structure `/structure` · Structure changes `/structure-changes` |
| Personnel | Personnel `/personnel` (instant search + filters) · Search across services `/search` · Change requests · Promotion eligibility · Fitness for duty · ID cards and letters · Personnel report |
| Attendance & Roster | Attendance `/attendance` · Leave and roster `/leave` |
| Reports | All reports `/reports` · Summaries · Scheduled reports · Due soon · Analytics (Tasks stays its own entry) |
| Logistics | All stock `/logistics` · Military vehicles · Weapons · Ammunition · Protective equipment · Food stores |

Weapons, Ammunition and Military vehicles keep their second row of tabs (register, inventory, holdings, and so on).
Training, Ranks, Payroll, Survivor benefits and the Administration entries are unchanged.
A hub's sidebar entry appears when any of its tabs is allowed, and opens the first allowed tab. A tab row is drawn only when at least two tabs are allowed.

Code: `hubs` and `SUB_HUBS` in `src/components/Layout.tsx`.

## Dashboard
- **Action & Workload**: pending approvals, reports awaiting review (three oldest) and outstanding tasks (next three, overdue chip). Empty rows shrink to one muted line.
- **Personnel & scope**: personnel by region, with scope and rank-catalogue figures as one line of facts under the chart (zero values omitted). Training progress sits beside it.
- **Fleet & Logistics**: reorder-alert badge in the heading, stock-line and asset alerts as one strip, then fleet, equipment and PPE panels.
- **Security & audit activity**: 24 h and 7 day volume, MFA, accounts, failed sign-ins and denied requests, the 7/30 day chart, and a tab switch between Recent activity and Audit exceptions (audit viewers only).
- The PDF export still lists every figure it listed before.

Code: `ActionWorkloadPanel`, `PersonnelScopePanel`, `SecurityAuditPanel` in `src/components/DashboardPanels.tsx`; wiring in `src/pages/Dashboard.tsx`; styles at the end of `src/styles.css`.

## Translations
Fifteen new keys in `en.ts` and `so.ts` (`nav.tab.*`, `nav.attendanceRoster`, `dash.actionWorkload`, `dash.fleetLogistics`, `dash.securityAudit`, and related). The Somali text is a draft for translator review, like the rest of `so.ts`.

## Official look (classification, dates, insignia, export stamps)
- **Classification banner:** a slim bar above and below every page. "OFFICIAL USE ONLY" everywhere; "CONFIDENTIAL · RESTRICTED ACCESS" (red) on payroll, survivors, fitness, weapons, ammunition, ID cards, users and audit pages (`RESTRICTED_PATHS` in `Layout.tsx`). It prints.
- **Dates:** `formatDay` and `formatDateTime` now give `01 DEC 2026` and `01 DEC 2026 · 1430` (`lib/format.ts`). Long dates and chart labels are unchanged.
- **Rank insignia:** `components/RankInsignia.tsx` draws shoulder boards as SVG from the rank name, then the `PA-01..PA-18` code. Used on the personnel list, profile, service summary, Ranks page and ID card. Unknown ranks show text only. The Commander of the Puntland Defense Forces appointment wears the Brigadier General board; the President / Commander-in-Chief wears the highest board (crest, three stars, crossed swords), a provisional design until the institution supplies the official one.
- **Export stamps:** PDFs built in the browser get a diagonal "name (username) - role - date UTC" watermark on every page. CSV exports from the server get a final line `OFFICIAL USE ONLY - exported by ...` (`lib/exportStamp.ts`, `api/client.ts`).
- Not covered: PDFs built by the server (for example the unit report) carry no watermark, and the stamps are added in the browser, so a person calling the API directly would not get them. A server-side stamp would close that.
