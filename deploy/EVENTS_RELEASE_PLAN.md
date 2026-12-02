# PNEC Events production release plan

Prepared December 1, 2026 for review. Status remains pending approval. The public API reported `ready` at `0002_announcements` on December 1. The deployment branch here is based on the OCS Docker/Compose backend preparation at `430ce39`. The operator must confirm the live image, Git revision, database engine, storage locations, and current schema before scheduling cutover.

## Source and approval gates

- The backend review PR tests its own `0001_pnec_release → 0002_events_calendar` chain. This production candidate retains the existing announcements migration and instead uses `0001_pnec_release → 0002_announcements → 0003_events_calendar`. Build the production backend from the exact approved production-candidate SHA. The current review image is unsuitable for the live revision.
- Review the Events backend and frontend drafts with Samarth. Obtain release approval and the database owner’s approval for the backup, rehearsal, cutover, and rollback. Capture exact candidate and rollback SHAs, image digests, Pages run IDs, and the recovery point.
- Use the existing OCS PNEC Compose project and GitHub Pages manual production workflow. The Render workflow is for the review environment. Use the production host's architecture when building the candidate image.
- Rehearse on an isolated restore of the owner-approved production backup with clone-only credentials. Confirm both the live engine/version and the restore procedure. Synthetic SQLite and MySQL verification tests a representative schema and does not replace this restore check.
- Preserve a verified backup of the pre-release database and uploads together, with the prior PNEC image, persistent mount mappings, private environment, and last known-good Pages artifact. Protect all credentials and production data.

## Migration

`0003_events_calendar` adds `end_datetime`, `category`, `status`, and `updated_at` to the existing `events` table. It populates existing rows with the `community` and `scheduled` defaults and copies `created_at` into missing `updated_at`. Existing records, IDs, `date` values, creator and media foreign keys, and the announcements table are preserved. There is no seed step. Readiness verifies the new revision and probes both the announcements table and the new Events columns.

During rehearsal, capture the schema and a private before/after comparison of existing Events columns, users, media links, and announcements. Confirm the only expected differences are the revision and additional Events columns/backfill. Check referential integrity and test authenticated CRUD and authorization on the isolated deployment.

Run the following only on the approved PNEC host after confirming the deployment checkout and candidate image, taking and verifying the final backup, and quiescing PNEC writers. For a clone, use an isolated copy of the deployment config and clone-only storage and credentials. The Compose service’s normal entrypoint uses a strict readiness gate, so the one-off migration explicitly uses Python.

```sh
test "$(git rev-parse HEAD)" = "${PNEC_APPROVED_BACKEND_SHA:?}" &&
docker compose -f docker-compose.yml config --quiet &&
docker compose -f docker-compose.yml run --rm --no-deps --entrypoint python pnec-api   -m flask --app main:app db current
```

Confirm `0002_announcements` before executing the migration. Stop if the actual version or schema differs from the signed-off rehearsal. If execution partially fails, keep writers quiesced and compare the current schema and data with the verified backup. The database owner must decide how to recover. MySQL DDL can survive a failed command.

```sh
docker compose -f docker-compose.yml run --rm --no-deps --entrypoint python pnec-api   -m flask --app main:app db upgrade 0003_events_calendar &&
docker compose -f docker-compose.yml run --rm --no-deps --entrypoint python pnec-api   -m flask --app main:app db current
```

Require `0003_events_calendar` and verify the same retention checks as in rehearsal. Leave the production database unseeded.

## Deployment sequence

1. After sign-off on the migration and data comparisons, start the approved backend image in the existing PNEC Compose project. Confirm the image digest, health status, loopback listener, and TLS routing. Check local and public `/api/ready` for `0003_events_calendar`, `/api/health`, existing announcements reads, public calendar and upcoming reads, and the production origin’s exact credentialed CORS and Events preflight for POST/PATCH/DELETE. Resume writes only after operator sign-off.
2. After frontend review and merge approval, wait for successful push CI on the exact frontend SHA on `main`. The current frontend production builder requires `0003_events_calendar`; the prior `0002_announcements` backend intentionally blocks publication.
3. With separate publication approval, dispatch **Deploy PNEC Production (GitHub Pages)** on `main`, setting `frontend_sha` to the approved full SHA. The workflow checks ancestry, post-merge CI, live API readiness and CORS, and browser regressions before deploying. Record the run URL and verify the public Calendar and Archive, the admin gate, desktop/mobile navigation, and readable Spanish labels. Use the disposable rehearsal to exercise CRUD with synthetic events. Publish only content explicitly supplied and approved by PNEC.
4. Monitor Events reads, auth/permission errors, readiness, announcements, and unrelated service health. Stop on any loss of data, unexpected revision, auth regression, or failed preflight.

## Rollback

- **Before frontend publication:** Keep the previously published frontend. If the new backend is healthy and the problem is frontend-only, leave the data and schema in place. Continue to verify the live API while the frontend is corrected.
- **Frontend-only after publication:** Keep the healthy `0003_events_calendar` backend. Use an approved frontend rollback commit on `main` containing the prior UI (or a targeted fix) with the current `0003_events_calendar` readiness gate retained. Run CI on that exact commit and verify its compatibility before dispatching. The old published SHA's build script pins `0002_announcements` and will fail its gate against the upgraded backend.
- **Backend or database rollback:** Quiesce writers and preserve the post-migration database and uploads as separate recovery evidence. The prior backend checks for `0002_announcements`, and destructive Alembic downgrade is blocked. Have the database owner restore the approved, verified pre-migration snapshot into a new database target. Reconcile post-snapshot writes and uploads before any switch, and document any accepted data loss explicitly. Validate the previous image against that restored target, switch only the PNEC service and storage mapping, and verify `/api/ready` returns `0002_announcements`. If the new UI was published, republish the previous approved frontend SHA after restoring the matching API. The last successful production Pages run before Events used `70ecaa8ac0110941dcead663939f166994f9ea29` in run `46359393967`. Record the operator-approved rollback run and repeat public smoke checks.

## References

- [Current production API readiness](https://powaynec-api.opencodingsociety.com/api/ready)
- [Previous production Pages run](https://github.com/samanviy17-crypto/pnec-frontend-review/actions/runs/46359393967)
- [Events backend review](https://github.com/samanviy17-crypto/pnec-backend-review/pull/2)
- [Events frontend review](https://github.com/samanviy17-crypto/pnec-frontend-review/pull/7)
- [Production-lineage preparation](https://github.com/samanviy17-crypto/pnec-backend-review/pull/1)
