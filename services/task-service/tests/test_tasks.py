import pytest
from fastapi.testclient import TestClient
from task_service.main import create_app
from contracts.tasks.models import TaskPriority, TaskStatus, TaskTargetDevice


@pytest.fixture
def client():
    app = create_app()
    return TestClient(app)


def test_health_endpoints(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    res_ready = client.get("/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["status"] == "ok"


def test_task_crud_lifecycle(client):
    # 1. Create Task
    create_payload = {
        "title": "Clean Downloads folder",
        "description": "Organize PDF and image files into subfolders",
        "target_device": "windows",
        "priority": "normal",
        "payload": {"folder": "C:/Users/User/Downloads"},
    }
    create_res = client.post("/api/v1/tasks", json=create_payload)
    assert create_res.status_code == 201
    task_data = create_res.json()
    task_id = task_data["id"]
    assert task_data["title"] == "Clean Downloads folder"
    assert task_data["status"] == "pending"

    # 2. Get Task
    get_res = client.get(f"/api/v1/tasks/{task_id}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == task_id

    # 3. List Tasks
    list_res = client.get("/api/v1/tasks")
    assert list_res.status_code == 200
    assert list_res.json()["total"] >= 1
    assert any(t["id"] == task_id for t in list_res.json()["items"])

    # 4. Update Task Status
    update_res = client.patch(
        f"/api/v1/tasks/{task_id}",
        json={"status": "running"},
    )
    assert update_res.status_code == 200
    assert update_res.json()["status"] == "running"


def test_approval_lifecycle(client):
    # 1. Create a task first
    task_res = client.post(
        "/api/v1/tasks",
        json={"title": "Delete temporary log files", "target_device": "windows"},
    )
    task_id = task_res.json()["id"]

    # 2. Request human approval (e.g. for destructive file deletion)
    approval_res = client.post(
        "/api/v1/approvals",
        json={
            "task_id": task_id,
            "action_type": "file_delete",
            "description": "Delete 15 outdated log files totaling 1.2 GB",
            "details": {"files": ["log1.txt", "log2.txt"]},
        },
    )
    assert approval_res.status_code == 201
    approval_id = approval_res.json()["id"]
    assert approval_res.json()["status"] == "pending"

    # Task should now be in AWAITING_APPROVAL status
    task_check = client.get(f"/api/v1/tasks/{task_id}").json()
    assert task_check["status"] == "awaiting_approval"

    # 3. List pending approvals (as Android companion would)
    pending_list = client.get("/api/v1/approvals?status=pending").json()
    assert any(a["id"] == approval_id for a in pending_list)

    # 4. Resolve approval (Approve)
    resolve_res = client.post(
        f"/api/v1/approvals/{approval_id}/resolve",
        json={"approved": True, "reason": "Looks good, proceed with cleanup"},
    )
    assert resolve_res.status_code == 200
    resolved_json = resolve_res.json()
    assert resolved_json["status"] == "approved"
    assert resolved_json["confirm_token"]
    assert resolved_json["args_hash"]
    assert resolved_json["confirm_token_expires_at"]
    assert resolved_json["resolved_by"] == "ui_user"

    # Task status resumes
    task_final = client.get(f"/api/v1/tasks/{task_id}").json()
    assert task_final["status"] == "running"


def test_task_ws_push_notifies_on_create(client):
    with client.websocket_connect("/api/v1/tasks/ws") as ws:
        hello = ws.receive_json()
        assert hello["type"] in ("connected", "task_available")

        res = client.post(
            "/api/v1/tasks",
            json={"title": "Push test task", "target_device": "windows"},
        )
        assert res.status_code == 201
        created_id = res.json()["id"]

        pushed = ws.receive_json()
        assert pushed["type"] == "task_available"
        assert pushed["task_id"] == created_id


def test_pending_queue_orders_by_priority_and_supports_cancel(client):
    from task_service.repositories.task_repository import task_repository

    t_low = client.post(
        "/api/v1/tasks",
        json={"title": "Low priority cleanup", "priority": "low", "agent_role": "file_agent"},
    ).json()
    t_crit = client.post(
        "/api/v1/tasks",
        json={"title": "Critical check", "priority": "critical", "agent_role": "desktop_agent"},
    ).json()
    t_high = client.post(
        "/api/v1/tasks",
        json={"title": "High check", "priority": "high", "agent_role": "research_agent"},
    ).json()

    pending = client.get("/api/v1/tasks?status=pending").json()["items"]
    ids_in_order = [t["id"] for t in pending]
    assert ids_in_order.index(t_crit["id"]) < ids_in_order.index(t_high["id"])
    assert ids_in_order.index(t_high["id"]) < ids_in_order.index(t_low["id"])

    # Update priority + cancel works cleanly
    patch_res = client.patch(f"/api/v1/tasks/{t_low['id']}", json={"priority": "high"})
    assert patch_res.status_code == 200
    assert patch_res.json()["priority"] == "high"

    cancel_res = client.post(f"/api/v1/tasks/{t_low['id']}/cancel")
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"
    assert task_repository.delete_task(t_crit["id"]) is True


def _task(client, job="job_1", **extra):
    body = {"title": "Copy", "payload": {"action": "copy_file"}, "parent_job_id": job, **extra}
    return client.post("/api/v1/tasks", json=body).json()


def _status(client, task):
    return client.get(f"/api/v1/tasks/{task['id']}").json()["status"]


def test_stopping_a_job_cancels_its_open_tasks_only(client):
    waiting, running, done, other = _task(client), _task(client), _task(client), _task(client, job="job_2")
    client.patch(f"/api/v1/tasks/{running['id']}", json={"status": "running"})
    client.patch(f"/api/v1/tasks/{done['id']}", json={"status": "completed"})

    res = client.post("/api/v1/tasks/jobs/job_1/cancel").json()
    assert {t["id"] for t in res["items"]} == {waiting["id"], running["id"]}
    assert [_status(client, t) for t in (waiting, running, done, other)] == ["cancelled", "cancelled", "completed", "pending"]

    # The agent was just creating another one. It must not be done either.
    assert _task(client)["status"] == "cancelled"


def test_a_cancelled_task_never_runs_again(client):
    task = _task(client, job="job_3")
    approval = client.post(
        "/api/v1/approvals", json={"task_id": task["id"], "action_type": "file_delete", "description": "Delete a.txt"}
    ).json()
    client.post(f"/api/v1/tasks/{task['id']}/cancel")
    assert client.get(f"/api/v1/approvals/{approval['id']}").json()["status"] == "rejected"

    # An Allow button that is still on a screen somewhere
    late = client.post(f"/api/v1/approvals/{approval['id']}/resolve", json={"approved": True}).json()
    assert late["status"] == "rejected" and not late.get("confirm_token")
    for state in ("running", "pending", "failed"):
        client.patch(f"/api/v1/tasks/{task['id']}", json={"status": state})
        assert _status(client, task) == "cancelled"
    asked_again = client.post(
        "/api/v1/approvals", json={"task_id": task["id"], "action_type": "file_delete", "description": "Delete a.txt"}
    ).json()
    assert asked_again["status"] == "rejected" and _status(client, task) == "cancelled"

    # It was finished before the stop arrived: that is what happened, so that is what is shown.
    client.patch(f"/api/v1/tasks/{task['id']}", json={"status": "completed"})
    assert _status(client, task) == "completed"
