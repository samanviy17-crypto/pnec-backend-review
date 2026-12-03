# PNEC Events and the December 1 CSP Database Models lesson

The Events hub extends PNEC’s existing Flask and SQLAlchemy calendar. The capstone work uses the same three model operations as the lesson and connects them to the public Events page and the administrator editor. [Open Coding Society lesson](https://pages.opencodingsociety.com/csp/database-models/)

The PNEC Capstone Kanban has no standalone Events calendar issue. The open page redesign issue explicitly covers Events and the calendar, so it is the review reference. The broader community-tools issue #7 is closed. The December 1 Terri agenda identifies stale event listings and calendar ownership as discussion topics. The hub puts the live calendar and upcoming list first and moves legacy event information into the archive. [Existing Kanban page redesign](https://github.com/samanviy17-crypto/pages/issues/5) · [Terri agenda](https://github.com/samanviy17-crypto/team-portfolio/issues/55)

## Model and schema

`Event` maps to the existing `events` table in [app/models/event.py](app/models/event.py). One row represents one event.

| Column | SQLAlchemy type | Required and constraints |
| --- | --- | --- |
| `id` | Integer | Required. Database-assigned primary key. |
| `title` | String(200) | Required. Between 1 and 200 characters after trimming API input. |
| `description` | Text | Optional. API accepts up to 10,000 characters. |
| `date` | DateTime | Required start datetime. Exposed as `start_datetime` by the model and API. The API also accepts and returns the existing `date` field. |
| `end_datetime` | DateTime | Optional. When supplied, must be later than the start. Legacy rows keep an unknown end. |
| `location` | String(200) | Optional. |
| `image_url` | String(500) | Optional. Preserves legacy media metadata. |
| `category` | String(32) | Required. Defaults to `community`. The model and API accept `community`, `training`, `meeting`, `drill`, and `other`. |
| `status` | String(16) | Required. Defaults to `scheduled`. The model and API accept `scheduled` and `cancelled`. |
| `created_by` | Integer | Foreign key to `users.id`. The API assigns the authenticated administrator. The column is nullable for historical rows and compatibility with existing user relationships. |
| `created_at` | DateTime | Required. SQLAlchemy supplies the UTC creation time. |
| `updated_at` | DateTime | SQLAlchemy supplies the UTC creation time and refreshes it on writes. The migration backfills older rows from `created_at`. The column is nullable for older application writers, and serialization falls back to `created_at`. |

Start and end represent Pacific Time, consistent with the existing calendar data. Timestamp inputs with explicit offsets are converted to Pacific Time at the API boundary. The frontend uses the same wall-clock dates and times for all visitors. Legacy date-only API inputs retain their original date as midnight Pacific.

The additive migration [0002_events_calendar.py](migrations/versions/0002_events_calendar.py) keeps the original columns, IDs, creator links, and media links. It adds four columns, defaults existing rows to `community` and `scheduled`, and copies `created_at` into missing `updated_at` values. It supports repeated upgrade commands and refuses a destructive downgrade. It creates no events. On a disposable review database, the existing `python -m flask --app main db upgrade` command applies the migration. Readiness checks the new revision.

## Applying the three homework hacks

### Hack 1. Update that saves

The status-only PATCH calls `update_status`. That method checks the allowed values before assignment. The shared model update validates and commits the change. SQLAlchemy updates the row identified by its primary key. The API returns HTTP 400 for an invalid status, and the previous status stays in the database.

```python
def update_status(self, status):
    if status not in self.STATUSES:
        raise ValueError('Invalid event status')
    return self.update({'status': status})
```

### Hack 2. Read by ID and by filter

`find(event_id)` delegates to SQLAlchemy’s primary-key lookup. `all_by()` adds conditions only for supplied filters and orders rows by start time and ID. Values are bound by SQLAlchemy. Upcoming events use a Pacific-time cutoff. The calendar query includes events that overlap the selected month, including events that started the previous month and extend into it.

```python
@classmethod
def find(cls, event_id):
    return db.session.get(cls, event_id)

# Inside all_by()
if category is not None:
    query = query.filter_by(category=category)
if status is not None:
    query = query.filter_by(status=status)
```

### Hack 3. Create safely and delete

`Event.create()` validates required fields, allowed values, and the date range before storing a row. The route gets the creator ID from the authenticated user. `Event.delete()` detaches any optional media links and deletes the event in the same transaction. A database failure rolls back the entire write and returns the standard JSON server error. Missing IDs return HTTP 404.

```python
# Inside Event.create()
try:
    self.validate()
    db.session.add(self)
    db.session.commit()
except (SQLAlchemyError, ValueError):
    db.session.rollback()
    raise
```

- The model contains these methods. [app/models/event.py](app/models/event.py)
- The routes handle permissions and JSON responses. [app/routes/events.py](app/routes/events.py)
- The service parses API payloads and supplies calendar date windows. [app/services/events_service.py](app/services/events_service.py)

## CRUD API

| Method and path | Access | Behavior |
| --- | --- | --- |
| `GET /api/events` | Public | Up to 50 upcoming or ongoing events, with optional `category` and `status`. |
| `GET /api/events/calendar?month=…&year=…` | Public | Events overlapping the requested month, with optional `category` and `status`. |
| `GET /api/events/<id>` | Public | One event or HTTP 404. |
| `POST /api/events` | Admin | Creates an event and returns HTTP 201. |
| `PATCH /api/events/<id>` | Admin | Edits supplied fields or cancels with `{"status":"cancelled"}`. |
| `DELETE /api/events/<id>` | Admin | Removes the event and returns HTTP 200. |

Writes follow PNEC’s existing Flask-Login role checks and CSRF middleware. Anonymous write requests return HTTP 401 and signed-in nonadministrators receive HTTP 403.

## Database to calendar

The frontend feature branch uses the shared OCS header, sidebar, cards, buttons, and PNEC form styles. The Events tab points to the existing Community Events URL. The archive and the existing admin URL remain reachable, and the admin URL opens the same editor inside the hub for verified administrators.

The hub imports its OCS UI Builder presentation in `pnec-frontend-review/_includes/events-hub.html`. The worker in `assets/js/api/events-api.js` uses the shared JSON request helper. The controller in `assets/js/pages/events-page.js` requests the selected month and the upcoming list from Flask, passes the category filter to both queries, and uses the response to mark days and build accessible event disclosures. Admin actions send a POST, PATCH, or DELETE, then request the lists again. Reloading the page reads committed data from the database. PNEC’s language preferences localize the interface and date formatting. The shared read-aloud controls can read visible event details. Event titles and descriptions are displayed as entered.

## OCS UI Builder integration

The frontend source is `pnec-frontend-review/_data/pnec_events.json`, a native `ocs-ui-page` export downloaded from the hosted editor. The Events Liquid adapter reads it through Jekyll’s `site.data`, following the same import pattern as the Preparedness Journey, Assessment, and Household Plan. [OCS UI Builder](https://pages.opencodingsociety.com/ui-builder/)

- The **Page header** supplies the hub title and archive link label. The **Columns** frame and its Heading blocks set the panel order, headings, and responsive width ratio.
- The **Card** names the accessible event detail group. Its **Key points** order controls where the start and end, category, location, and description are rendered for records returned by the API.
- The filter **Heading** and **Key points** supply the label and category choices. The editor **Headings**, **Link cards**, and **Buttons** supply the editor labels, field order, time-zone guidance, and action labels. Known category keys and canonical URL fragments identify the controls.

The hosted registry has a Class Calendar block tied to OCS course data. PNEC supplies the calendar grid, event selection, native form inputs, and accessibility behavior in `_includes/events-calendar-panel.html`, `_includes/events-editor.html`, and `assets/js/pages/events-page.js` in the frontend repository. The existing PNEC backend still owns authentication, field and status validation, CRUD, and persistence. The Builder document contains presentation data and no event records or account data.

## How the UI Builder, frontend, API, and database interact

```mermaid
flowchart LR
    B[OCS UI Builder] -->|Native JSON export| J[Jekyll and Liquid adapter]
    J -->|OCS Grammar markup| UI[Events calendar and editor]
    UI -->|Public GET or admin POST PATCH DELETE| A[Flask Events API]
    A -->|Role check, validation, SQLAlchemy| E[(events)]
    E -->|created_by FK| U[(users)]
    M[(media_posts)] -->|event_id FK| E
    A -->|JSON dates, status, and categories| UI
```

## OCS Grammar audit

The audit compared the PNEC implementation with upstream OCS Pages commit `4fac66026535c935b5c65126322639d25015ecc4`. The scoped Sass import contains attributed upstream component rules and the `surface`, `kicker`, and `accent-tint` mixins. The live grammar compiles into the Jekyll stylesheet and uses PNEC’s existing preference tokens. [Grammar reference][grammar] · [Button grammar][button] · [Builder registry][registry] · [Builder renderer][renderer] · [School calendar block][school] · [OCS calendar backend contract][calendar]

| Events component | OCS Grammar in use | PNEC exception or responsibility |
| --- | --- | --- |
| Hub heading and archive/admin actions | `header.ocs__stack`, `ocs__links`, and `ocs__btn`; the primary action uses `accent fill`. [Hub][hub] | Liquid allows the canonical archive destination and renders permission-sensitive actions. |
| Calendar and upcoming layout | `ocs__split` and `ocs__split--aside-end` from the Builder Columns frame, plus `ocs__card` and `ocs__section-title` for the panels. [Hub][hub] [Calendar panel][panel] | The Events breakpoint stacks both panels early when calendar controls need room. |
| Month controls and day grid | `ocs__card-header`, `ocs__btn--icon`, `ocs__btn-icon`, and `ocs__btn` on days. OCS `base-grid` and `accent-tint` style the grid and selected day. [Calendar panel][panel] [Controller][controller] [Sass][scss] | The OCS Class Calendar is configured by course, and the OCS Calendar application has its own Spring endpoints, periods, and roles. PNEC implements Pacific month arithmetic, filtered reads, event markers, keyboard buttons, and status announcements. |
| Event details and archive disclosure | Native `details/summary` wraps an `ocs__card` for API fields; the archive’s new disclosure also uses `ocs__card`. [Hub][hub] [Controller][controller] [Archive][archive] | PNEC populates the card from the API, keeps event text literal, and applies Builder Key points order. Existing historical article layout is retained. |
| Filters and editor | `ocs__field`, `ocs__label`, `ocs__input`, and `ocs__split` for form grouping. [Hub][hub] [Editor][editor] | PNEC owns the native control types, keys, required fields, safe labels, and error/permission handling. Builder Key points and Link cards carry presentation choices. |
| CRUD, calendar navigation, and retry buttons | `ocs__btn` and `ocs__links` for script-generated action rows, editor actions, retry, and calendar export. [Calendar panel][panel] [Editor][editor] [Controller][controller] | PNEC binds behavior through its existing DOM hooks and keeps touch target sizes and visible keyboard focus. |
| Global navigation | The existing data-driven OCS header and contextual navigation render the sixth category and current-page markers. [Navigation data][navigation] [Shared header][header] | The Events tab, archive, and legacy admin route use the shared PNEC navigation adapter and role checks. |
| Typography, spacing, and theme | `kicker`, `surface`, native stack/split spacing, toolkit Sass spacing tokens, and shared `--pref-*`, `--panel`, and `--ui-border` values. [Vendored grammar][vendor] [Sass][scss] | Shared PNEC button shape and contrast tokens, compact mobile padding, calendar markers, disclosure layout, and localized labels remain scoped to Events. TTS uses the existing site read-aloud control. |
| Builder export grammar | Native v1 `ocs-ui-page` with registered Stack/Columns frames and Page header, Heading, Card, Key points, Link cards, and Buttons blocks. [JSON export][export] | Stable block IDs and allowlisted field anchors identify PNEC controls. Exported presentation is imported at build time and carries no event or account records. |

[grammar]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_sass/open-coding/README.md
[button]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_sass/open-coding/elements/buttons/button-grammar.md
[registry]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_projects/systems/ui-builder/data/ui_builder.yml
[renderer]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_projects/systems/ui-builder/js/render.js
[school]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_projects/systems/ui-builder/data/ui_builder_school.yml
[calendar]: https://github.com/Open-Coding-Society/pages/blob/4fac66026535c935b5c65126322639d25015ecc4/_projects/systems/calendar/README.md#api-endpoints

[hub]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_includes/events-hub.html
[panel]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_includes/events-calendar-panel.html
[editor]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_includes/events-editor.html
[controller]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/assets/js/pages/events-page.js
[archive]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/pages/events-archive.html
[navigation]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_data/ocs_navigation.yml
[header]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_includes/ocs-header.html
[vendor]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_sass/vendor/ocs/_events-grammar.scss
[scss]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_sass/_ocs-pnec.scss
[export]: https://github.com/samanviy17-crypto/pnec-frontend-review/blob/feature/events-calendar/_data/pnec_events.json

## CSP lesson submission notes

- **Popcorn prediction and observed output.** The object says `handled` and the table says `new`. The starter changes the Python attribute without executing and committing a database update.
- **Homework Hack 1.** The original starter went from 4/7 to **7/7** after completing `update_status`.
- **Homework Hack 2.** The original starter went from 1/7 to **7/7** after implementing `find` and `all_by`.
- **Homework Hack 3.** The original starter went from 2/6 to **6/6** after adding rollback and deletion.
- **Reflection #2.** The schema and CRUD request mapping above supply the project reflection. The lesson’s runner tests were executed locally using the notebook with its test sections intact. No personal MCQ score or classroom submission was recorded. [Lesson checklist](https://pages.opencodingsociety.com/csp/database-models/)

## Verification

| Check | Actual result |
| --- | --- |
| Backend Events tests, `pytest -q tests/test_events.py` | **8 passed.** Covered all CRUD operations, fresh-session persistence, invalid status and date validation, filtering, month overlap, role enforcement, write rollback, and additive migration with legacy creator and media links. |
| Full backend suite, `pytest -q --disable-warnings` | **202 passed.** The two expected head assertions now check `0002_events_calendar`; adoption, metadata parity, repeat upgrades, rollback refusal, and unexpected schema checks remain intact. |
| Disposable MySQL 8.4.13 | **Passed.** Executed the frozen baseline, inserted a synthetic legacy user/event/media fixture, ran the Events upgrade twice, verified timestamp/category/status backfill and both relationships, exercised the downgrade guard, and checked authenticated create/update/delete and filtered persistence over PyMySQL. The container used the official `mysql:8.4` image and exposed its disposable database on loopback only. |
| Frontend Node suite | **10 passed, 0 failed.** Ran the exact test targets and offline guard from `package.json`. |
| Jekyll review build and generated paths | **Passed.** Validated runtime configuration for 40 pages and local links/assets across 41 HTML files. |
| Frontend redesign browser suite | **Passed.** The navigation regression checked 102 route/viewport combinations, all six categories, contextual links, keyboard/drawer behavior, and four roles. The other checks covered 160 route/viewport combinations, preferences across eight themes and four widths, fire/login, and Helper Bot voice UI. |
| Cross-repository release suite | **10 of 10 scripts passed.** The profile calendar route checks the new always-visible upcoming list and the monthly grid. Production-contract checks were local. |
| Chromium with built frontend and disposable Flask/SQLite | **Passed.** Exercised navigation, keyboard day selection and responsive layout at 320, 390, 768 and 1280 CSS px; create/edit/cancel/delete; validation and category filtering; fresh GET after reload; loading, empty and error states; Spanish labels; and shared read-aloud dispatch with a synthetic compatible voice. A Tokyo browser context still displayed Pacific event times. |
| Hosted OCS UI Builder round-trip | **Passed.** Imported, switched Phone/Desktop, and downloaded native JSON. A second editor session changed layout, labels and card field order. An isolated Jekyll build reflected those changes on both Events URLs. The editor used browser-local storage, with remote writes disabled. |
| Device audio | Audible playback on a physical device was outside the browser-stub check. |

The work used local feature branches, disposable databases, and synthetic event data.

## Screenshots

| Screenshot | What it shows |
| --- | --- |
| [Desktop Events calendar](docs/events-evidence/desktop-calendar.png) | Month grid, selected day, category filter, upcoming list, and active Events tab. |
| [Mobile Events calendar](docs/events-evidence/mobile-calendar.png) | Stacked layout and keyboard-accessible day controls at 390 CSS px. |
| [Event creation form](docs/events-evidence/creation-form.png) | Administrator editor and the PNEC-validated start and end fields. |
| [Event details](docs/events-evidence/event-details.png) | Expansion of a synthetic event with time, category, location and description. |
| [OCS UI Builder import](docs/events-evidence/ocs-ui-builder.png) | Native Events JSON in the hosted Builder editor. |
| [CRUD persistence after reload](docs/events-evidence/crud-persistence.png) | The edited synthetic event is still cancelled after reload. The test independently checked the API and deleted the event. |
| [Passing test output](docs/events-evidence/passing-tests.png) | Selected output from the full backend suite, MySQL rehearsal, frontend checks, browser integration and lesson runners. |
