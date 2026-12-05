"""Easy-to-read tests for the /chat/ endpoint and database chat tools."""

from app import models
from app.services import ai_provider
from app.services.chat_tools.dispatcher import dispatch_tool
from tests.conftest import auth_headers_for, make_user


def test_chat_requires_login_and_verified_email(client, db_session):
    # No token -> 401
    unauth = client.post("/chat/", json={"message": "How many open issues?"})
    assert unauth.status_code == 401

    # Unverified user -> 403
    unverified = make_user(
        db_session,
        "Unverified",
        "unv@campus.edu",
        models.UserRole.STUDENT,
        is_verified=False,
    )
    forbidden = client.post(
        "/chat/",
        headers=auth_headers_for(unverified),
        json={"message": "Hello"},
    )
    assert forbidden.status_code == 403


def test_chat_rejects_empty_message(client, db_session):
    user = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)
    res = client.post("/chat/", headers=auth_headers_for(user), json={"message": ""})
    assert res.status_code == 422


def test_chat_returns_offline_message_when_no_ai_configured(client, db_session, monkeypatch):
    user = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)

    # Ensure neither OpenAI nor local Ollama is used during test
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(ai_provider, "_is_ollama_port_open", lambda: False)

    res = client.post(
        "/chat/",
        headers=auth_headers_for(user),
        json={"message": "How many issues are open?"},
    )

    assert res.status_code == 200
    assert "AI service is currently offline" in res.json()["answer"]
    assert res.json()["tool_used"] is None


def test_chat_returns_mocked_ai_response(client, db_session, monkeypatch):
    user = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)

    async def fake_process_message(db, message, current_user):
        return {"answer": f"Hi {current_user.name}, there are 2 open issues.", "tool_used": "count_unresolved_issues"}

    monkeypatch.setattr("app.routers.chat.process_message", fake_process_message)

    res = client.post(
        "/chat/",
        headers=auth_headers_for(user),
        json={"message": "How many open issues?"},
    )

    assert res.status_code == 200
    assert res.json() == {
        "answer": "Hi Student, there are 2 open issues.",
        "tool_used": "count_unresolved_issues",
    }


def test_chat_tools_dispatcher_reads_real_db_data(db_session):
    # Arrange: seed 1 student, 1 staff, 2 issues (1 OPEN, 1 RESOLVED), and 1 audit log
    student = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)
    staff = make_user(db_session, "Staff", "stf@campus.edu", models.UserRole.STAFF)

    open_issue = models.Issue(
        title="Broken Window",
        description="Library window cracked",
        category=models.Category.CLASSROOM,
        priority=models.Priority.HIGH,
        status=models.Status.OPEN,
        user_id=student.id,
        assigned_employee_id=staff.id,
    )
    resolved_issue = models.Issue(
        title="Slow WiFi",
        description="Fixed router",
        category=models.Category.INTERNET,
        priority=models.Priority.LOW,
        status=models.Status.RESOLVED,
        user_id=student.id,
        assigned_employee_id=staff.id,
    )
    db_session.add_all([open_issue, resolved_issue])
    db_session.commit()
    db_session.refresh(open_issue)

    db_session.add(models.AuditLog(issue_id=open_issue.id, user_id=student.id, action="Created issue"))
    db_session.commit()

    # Act & Assert: test each chat tool function
    assert dispatch_tool(db_session, student, "count_unresolved_issues", {}) == {"unresolved_issues_count": 1}

    stats = dispatch_tool(db_session, student, "get_system_statistics", {})["system_statistics"]
    assert stats["total_issues"] == 2
    assert stats["open_issues"] == 1
    assert stats["resolved_issues"] == 1

    recent = dispatch_tool(db_session, student, "get_recent_issues", {"limit": 5})["recent_issues"]
    assert len(recent) == 2

    mine = dispatch_tool(db_session, student, "get_user_reported_issues", {})
    assert mine["total_found"] == 2

    found = dispatch_tool(db_session, student, "get_issue_by_id", {"issue_id": open_issue.id})
    assert found["issue_details"]["title"] == "Broken Window"

    missing = dispatch_tool(db_session, student, "get_issue_by_id", {"issue_id": 99999})
    assert "No issue found" in missing["error"]

    history = dispatch_tool(db_session, student, "get_issue_audit_history", {"issue_id": open_issue.id})
    assert history["audit_history"][0]["action"] == "Created issue"

    unknown = dispatch_tool(db_session, student, "non_existent_tool", {})
    assert "Unknown tool name" in unknown["error"]
