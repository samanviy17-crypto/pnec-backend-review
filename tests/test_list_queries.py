from sqlalchemy import event
from app import db
from app.models.operations import (
    SupplyDrive,
    SupplyPledge,
    ResidentCheckIn,
    HazardReport,
    VolunteerTask,
    TaskSignup,
)
from tests.test_preparedness import accounts  # noqa: F401
from datetime import datetime


def test_lists(app, accounts):
    owner = accounts["staff"]
    ids = [accounts["resident"], accounts["neighbor"], accounts["coordinator"]]
    drive = SupplyDrive(title="Main", goal=10, unit="kits")
    db.session.add(drive)
    db.session.flush()
    for i, user in enumerate(ids):
        task = VolunteerTask(
            title=str(i),
            created_by=owner.id,
            starts_at=datetime(2027, 1, i + 1),
            capacity=5,
            neighborhood_id=user.neighborhood_id,
        )
        db.session.add(task)
        db.session.flush()
        db.session.add_all(
            [
                TaskSignup(task_id=task.id, user_id=user.id),
                SupplyDrive(title=str(i), goal=10, unit="kits"),
                SupplyPledge(
                    user_id=user.id, drive_id=drive.id, quantity=2, fulfilled=i == 1
                ),
                ResidentCheckIn(
                    user_id=user.id, neighborhood_id=user.neighborhood_id, status="safe"
                ),
                HazardReport(
                    user_id=user.id,
                    neighborhood_id=user.neighborhood_id,
                    category="tree",
                    description="fixture",
                    location="fixture",
                ),
            ]
        )
    db.session.commit()
    paths = {
        "supply-drives": "drives",
        "supply-drives/%d/pledges" % drive.id: "pledges",
        "volunteer/tasks": "tasks",
        "check-ins": "check_ins",
        "hazards": "hazards",
    }
    headers = {"Authorization": "Bearer " + owner.auth_token}
    for path, key in paths.items():
        statements = []

        def record(conn, cursor, stmt, *args):
            if stmt.lstrip().upper().startswith("SELECT"):
                statements.append(stmt)

        db.session.remove()
        event.listen(db.engine, "before_cursor_execute", record)
        try:
            response = app.test_client().get("/api/" + path, headers=headers)
        finally:
            event.remove(db.engine, "before_cursor_execute", record)
        assert response.status_code == 200
        rows = response.json[key]
        assert len(rows) == (4 if key == "drives" else 3)
        if key == "drives":
            assert [r["pledged"] for r in rows] == [0, 0, 0, 4]
        if key == "tasks":
            assert all(len(r["volunteers"]) == 1 and not r["signed_up"] for r in rows)
        print("SELECTS", path, len(statements))
        assert len(statements) <= {"drives": 2, "tasks": 4, "pledges": 3}.get(key, 2)
