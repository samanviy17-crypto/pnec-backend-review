# PNEC Events and the December 1 CSP Database Models lesson

The Events hub extends PNEC’s existing Flask and SQLAlchemy calendar. The capstone work uses the same three model operations as the lesson and connects them to the public Events page and the administrator editor. [Open Coding Society lesson](https://pages.opencodingsociety.com/csp/database-models/)

The PNEC Capstone Kanban already tracks this area in **Add connected PNEC preparedness and community tools**. The Events implementation uses that issue as its tracking reference and follows the existing tool-first page redesign. The December 1 Terri agenda identifies stale event listings and calendar ownership as discussion topics. The hub puts the live calendar and upcoming list first and moves legacy event information into the archive. [Existing Kanban issue](https://github.com/samanviy17-crypto/team-portfolio/issues/7) · [Page redesign](https://github.com/samanviy17-crypto/pages/issues/5) · [Terri agenda](https://github.com/samanviy17-crypto/team-portfolio/issues/55)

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

The model contains these methods. [app/models/event.py](app/models/event.py)  
The routes handle permissions and JSON responses. [app/routes/events.py](app/routes/events.py)  
The service parses API payloads and supplies calendar date windows. [app/services/events_service.py](app/services/events_service.py)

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

The hosted registry provides presentation components. PNEC supplies the calendar grid, event selection, native form inputs, and accessibility behavior in `_includes/events-calendar-panel.html`, `_includes/events-editor.html`, and `assets/js/pages/events-page.js` in the frontend repository. The existing PNEC backend still owns authentication, field and status validation, CRUD, and persistence. The Builder document contains presentation data and no event records or account data.

## Verification

| Check | Actual result |
| --- | --- |
| Backend Events tests, `pytest -q tests/test_events.py` | **8 passed.** Covered all CRUD operations, fresh-session persistence, invalid status and date validation, filtering, month overlap, role enforcement, write rollback, and additive migration with legacy creator and media links. |
| Full backend suite, `pytest -q --disable-warnings` | **200 passed, 2 failed.** Both existing failures in `tests/test_release_preparation.py` assert that the Alembic head stays at `0001_pnec_release` after upgrading. The actual head is `0002_events_calendar`. |
| Existing frontend Node tests | **10 passed.** Ran the test targets listed in `package.json` using the local Playwright Node executable. |
| Jekyll review build | **Passed.** `python3 scripts/build-pages.py --destination /tmp/pnec-events-site` built the project site and verified runtime configuration on 40 pages. The generated link and asset check passed across 41 HTML files. |
| Chromium → built Jekyll frontend → disposable Flask/SQLite | **Passed.** Checked public navigation and keyboard day selection at 320, 390, 768, and 1280 CSS px, the archive link and legacy admin URL, admin create/edit/cancel/delete, validation, category filtering, persistence across reloads, and loading, error, and retry states. A browser set to Tokyo still displayed Pacific event times. The Builder-selected width ratio, form and filter labels, and accessible detail group were checked in the browser. Spanish interface labels and read-aloud dispatch passed using a synthetic compatible voice. |
| Hosted OCS UI Builder round-trip | **Passed.** Imported, switched between Phone and Desktop previews, and downloaded the native JSON. Reopened the export and edited the hub and filter labels, panel ratio, card label and field order, and form label in the editor. A separate Jekyll build using that re-export reflected the changes at both Events URLs, including the existing required title input. The hosted editor used its browser-local store for this test. |
| Existing navigation regression script | **Failed** at its exact five-tab expectation. The new browser tests cover the Events tab without changing the existing regression script. |

The integration run used `pnec-frontend-review/scripts/test-events-calendar.py` with the project-site build served on loopback and `scripts/local-review-backend.py` running a migrated SQLite database with a synthetic administrator. MySQL execution and audible device playback remain unverified.

Both repository changes are on local `feature/events-calendar` branches. Test listings were confined to the disposable database.
