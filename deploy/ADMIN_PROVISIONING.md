# PNEC administrator provisioning

The running OCS service stays on its deployed Events image. Use the reviewed
maintenance revision to build a separate image, then run the CLI as the image's
unprivileged user in a one-off container with no network or published ports.
Its only host mount is the database directory. The maintenance env file is
private and independent of the production Compose env file. The key created
below is for the maintenance process only. Account credentials are entered
twice at the hidden prompt. Use a password manager to generate a unique
password with at least 16 characters, mixed case, digits and symbols.

The CLI requires SQLite on `0003_events_calendar` and interactive confirmation.
It acquires a SQLite write lock before checking the schema, email, and change
reference. The account and its security event commit together. The audit event
links the affected account ID to the private change ticket, which must identify
the approving owner and operator. Keep that ticket current. Security events
follow the application's retention policy, so CLI rollback requires the
original provisioning event still to be present. Existing accounts and the
first-admin seed are outside the scope of the command.

## Cockpit preparation and isolation

Run shell lines individually in the same terminal and stop on a failed command.
The production owner should provide the reviewed Git bundle and full commit SHA
through the approved transfer channel. The bundle contains source code only.

```sh
curl -fsS http://127.0.0.1:8630/api/ready
docker inspect -f '{{.Name}} {{.State.Running}}{{range .Mounts}}{{println}}{{.Source}} -> {{.Destination}}{{end}}' pnec-production-pnec-api-1
sudo -v
sudo sqlite3 --version
umask 077
work=$(mktemp -d /home/ubuntu/pnec-admin-maintenance.XXXXXX)
printf 'Reviewed bundle absolute path: '; read -r bundle
printf 'Approved full maintenance SHA: '; read -r approved_sha
git -C /home/ubuntu/pnec-backend-review bundle verify "$bundle"
git -C /home/ubuntu/pnec-backend-review fetch "$bundle" refs/heads/release/events-production-prep
test "$(git -C /home/ubuntu/pnec-backend-review rev-parse FETCH_HEAD)" = "$approved_sha"
(umask 022; git -C /home/ubuntu/pnec-backend-review worktree add --detach "$work/src" "$approved_sha")
docker build -t "pnec-admin-maintenance:$approved_sha" "$work/src"
image=$(docker image inspect -f '{{.Id}}' "pnec-admin-maintenance:$approved_sha")
docker image inspect -f '{{.Config.User}}' "$image"
```

Confirm readiness at `0003_events_calendar`, the approved production mount,
and image user `10001:10001`. The source checkout above is separate from the
production checkout. The following example uses the previously verified SQLite
directory and account IDs. Confirm those locally before proceeding.

```sh
dbdir=/home/ubuntu/pnec-production-data/db
db="$dbdir/pnec.db"
sudo sqlite3 -readonly "$db" "SELECT id,role,is_active FROM users WHERE id IN (1,12) ORDER BY id;"
sudo sqlite3 -readonly -bail "$db" ".backup '$work/before.sqlite3'"
sudo sha256sum "$work/before.sqlite3" > "$work/before.sha256"
sudo sha256sum -c "$work/before.sha256"
sudo install -d -m 0700 -o 10001 -g 10001 "$work/clone"
sudo install -m 0600 -o 10001 -g 10001 "$work/before.sqlite3" "$work/clone/pnec.db"
sudo cmp "$work/before.sqlite3" "$work/clone/pnec.db"
sudo sqlite3 -readonly "$work/clone/pnec.db" 'PRAGMA integrity_check; PRAGMA foreign_key_check; SELECT version_num FROM alembic_version;'
maintenance_key=$(openssl rand -base64 48)
printf '%s\n' "SECRET_KEY=$maintenance_key" FLASK_ENV=production FRONTEND_URL=https://powaynec.opencodingsociety.com DATABASE_URL=sqlite:////maintenance/pnec.db UPLOAD_FOLDER=/tmp SECURITY_STATE_PATH=/tmp/pnec-maintenance-limits.json > "$work/cli.env"
unset maintenance_key
```

Expect the verified original roles, a matching checksum and copy, and only
`ok` and `0003_events_calendar` from the integrity check. The rehearsal
mounts the clone, with no production mounts. Use a throwaway password at its
hidden prompts. Confirm the printed ID and substitute it at the prompt below.

```sh
docker run --rm -it --network none --read-only --tmpfs /tmp --env-file "$work/cli.env" --mount "type=bind,src=$work/clone,dst=/maintenance" --entrypoint flask "$image" --app main:app provision-admin --email operator-rehearsal@example.test --display-name 'Operator rehearsal' --change-ref rehearsal-01
printf 'Rehearsal account ID: '; read -r rehearsal_id
docker run --rm -it --network none --read-only --tmpfs /tmp --env-file "$work/cli.env" --mount "type=bind,src=$work/clone,dst=/maintenance" --entrypoint flask "$image" --app main:app rollback-admin-provision --user-id "$rehearsal_id" --change-ref rehearsal-01
sudo sqlite3 -readonly "$work/clone/pnec.db" "SELECT id,role,is_active FROM users WHERE id IN (1,12) OR email='operator-rehearsal@example.test' ORDER BY id; PRAGMA integrity_check; PRAGMA foreign_key_check;"
sudo sha256sum -c "$work/before.sha256"
```

Expect the original roles, the rehearsal account now a resident, and no
integrity or foreign-key errors. The rollback preserves the new account and
removes its admin access. Disabling or deleting the new account requires a
separate decision.

## Stop for production execution approval

The operator should record the approved SHA, built image ID, approved new
account email and display name, private change reference, verified snapshot and
rehearsal outcome. Confirm the snapshot is fresh for the authorized window. If
it is stale, take and verify a new snapshot and rehearse against a fresh copy.
No live write occurs in the preparation above.

Only after execution approval, read back the live roles and readiness again.
Run the following once. The mount changes from the isolated clone to the
verified live database directory. Use a new approved account address and a
private change reference that has never been used for provisioning.

```sh
printf 'Approved new email: '; read -r new_email
printf 'Approved display name: '; read -r new_name
printf 'Private change reference: '; read -r change_ref
docker run --rm -it --network none --read-only --tmpfs /tmp --env-file "$work/cli.env" --mount "type=bind,src=$dbdir,dst=/maintenance" --entrypoint flask "$image" --app main:app provision-admin --email "$new_email" --display-name "$new_name" --change-ref "$change_ref"
printf 'New account ID from provisioning output: '; read -r new_id
[[ "$new_id" =~ ^[1-9][0-9]*$ ]]
sudo sqlite3 -readonly "$db" "SELECT id,role,is_active FROM users WHERE id IN (1,12,$new_id) ORDER BY id;"
sudo sqlite3 -readonly "$db" "SELECT kind,detail,json_extract(extra_json,'$.target_user_id') FROM security_events WHERE kind='admin_provisioned' AND json_extract(extra_json,'$.target_user_id')=$new_id ORDER BY id DESC LIMIT 1;"
sudo sqlite3 -readonly "$db" "ATTACH DATABASE '$work/before.sqlite3' AS snapshot; SELECT count(*) FROM (SELECT * FROM snapshot.users WHERE id IN (1,12) EXCEPT SELECT * FROM main.users WHERE id IN (1,12));"
curl -fsS http://127.0.0.1:8630/api/ready
curl -fsS https://powaynec-api.opencodingsociety.com/api/ready
```

Expect the additional active admin, original roles, zero differing original
rows and readiness on `0003_events_calendar`. A concurrent change to either
existing account may show as a difference and needs private investigation.
Record the printed ID and check that the new account can sign in and open
Manage Events without saving. If a terminal disconnects or reports a database
error, read back the account and audit state before attempting another write.

If authorized to reverse the grant, use the new printed account ID and the
same change reference. The command refuses the original administrator's ID
because it has no matching provisioning event. It also refuses to remove the
last active administrator.

```sh
printf 'Approved rollback account ID: '; read -r new_id
docker run --rm -it --network none --read-only --tmpfs /tmp --env-file "$work/cli.env" --mount "type=bind,src=$dbdir,dst=/maintenance" --entrypoint flask "$image" --app main:app rollback-admin-provision --user-id "$new_id" --change-ref "$change_ref"
[[ "$new_id" =~ ^[1-9][0-9]*$ ]]
sudo sqlite3 -readonly "$db" "SELECT id,role,is_active FROM users WHERE id IN (1,12,$new_id) ORDER BY id;"
curl -fsS https://powaynec-api.opencodingsociety.com/api/ready
```

Confirm the target now reports `resident` in its session and can no longer open
the editor. Retain the private snapshot pursuant to the production backup policy.
A whole-database restore is disaster recovery and requires separate approval
and reconciliation of writes since the snapshot.
