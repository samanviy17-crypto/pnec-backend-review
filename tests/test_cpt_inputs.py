"""Shared integration checks by OpenAI Codex. No individual CPT algorithms."""
import json
import os
from pathlib import Path

from app import db
from tests.test_events import EVENT
from tests.test_preparedness import accounts, task_data


def test_cpt_inputs(app, accounts, admin_client):
    tokens = {name: user.auth_token for name, user in accounts.items()}

    def request(method, path, data=None, who="resident"):
        response = app.test_client().open("/api" + path, method=method, json=data,
            headers={"Authorization": "Bearer " + tokens[who]})
        assert response.status_code in (200, 201)
        return response.get_json()

    request("PATCH", "/preparedness", {
        "household_size": 4, "items": {"water": True, "first_aid": True},
        "meeting_point": "Synthetic private point",
    })
    task = request("POST", "/volunteer/tasks", task_data(accounts), "coordinator")
    request("POST", f"/volunteer/tasks/{task['id']}/signup", {})
    hazard = request("POST", "/hazards", {
        "category": "tree", "location": "Synthetic location", "description": "Synthetic details",
        "neighborhood_id": accounts["resident"].neighborhood_id,
    })
    response = admin_client.post("/api/events", json=EVENT)
    assert response.status_code == 201
    event_id = response.json["event"]["id"]
    db.session.remove()
    plan = request("GET", "/preparedness")
    assert plan["household_size"] == 4 and plan["items"]["water"]
    assert request("GET", "/preparedness", who="neighbor")["items"] == {}
    tasks = request("GET", "/volunteer/tasks")["tasks"]
    own = next(t for t in tasks if t["id"] == task["id"])
    assert own["signed_up"] and own["claimed_count"] == 1 and "volunteers" not in own
    reports = request("GET", "/hazards", who="coordinator")["hazards"]
    assert any(h["id"] == hazard["id"] for h in reports)
    assert request("GET", "/hazards", who="other_coordinator")["hazards"] == []
    calendar = app.test_client().get("/api/events/calendar?month=2&year=2090").json["events"]
    public = app.test_client().get(f"/api/events/{event_id}").json["event"]
    assert public in calendar and public["status"] == "scheduled"
    # Optional transport solely for the disposable, network-disabled test harness.
    if os.environ.get("CPT_SYNTHETIC_OUTPUT") == "1":
        Path("/tmp/cpt.json").write_text(json.dumps(
            dict(plan=plan, task=own, reports=reports, event=public, calendar=calendar)
        ))
