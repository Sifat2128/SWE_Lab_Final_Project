"""Easy-to-read tests for issue comments, voting, and audit log history."""

from app import models
from tests.conftest import auth_headers_for, make_user


def _seed_issue(db_session):
    """Create an owner student, another student, assigned staff, faculty, admin, and 1 issue."""
    owner = make_user(db_session, "Owner", "owner@campus.edu", models.UserRole.STUDENT)
    other_student = make_user(db_session, "Other", "other@campus.edu", models.UserRole.STUDENT)
    staff = make_user(db_session, "Staff", "staff@campus.edu", models.UserRole.STAFF)
    faculty = make_user(db_session, "Faculty", "faculty@campus.edu", models.UserRole.FACULTY)
    admin = make_user(db_session, "Admin", "admin@campus.edu", models.UserRole.ADMIN)

    issue = models.Issue(
        title="Cleanliness issue",
        description="Trash bin overflowing near gate",
        category=models.Category.CLEANLINESS,
        priority=models.Priority.MEDIUM,
        status=models.Status.OPEN,
        user_id=owner.id,
        assigned_employee_id=staff.id,
    )
    db_session.add(issue)
    db_session.commit()
    db_session.refresh(issue)

    db_session.add(models.AuditLog(issue_id=issue.id, user_id=owner.id, action="Owner created issue"))
    db_session.commit()

    return {
        "owner": owner,
        "other_student": other_student,
        "staff": staff,
        "faculty": faculty,
        "admin": admin,
        "issue": issue,
    }


def test_comments_allowed_for_owner_and_assigned_staff(client, db_session):
    ctx = _seed_issue(db_session)
    issue_id = ctx["issue"].id

    # Owner student adds a comment
    res1 = client.post(
        f"/issues/{issue_id}/comments",
        headers=auth_headers_for(ctx["owner"]),
        json={"content": "Please check soon."},
    )
    assert res1.status_code == 200
    assert res1.json()["content"] == "Please check soon."
    assert res1.json()["user_info"]["name"] == "Owner"

    # Assigned staff replies
    res2 = client.post(
        f"/issues/{issue_id}/comments",
        headers=auth_headers_for(ctx["staff"]),
        json={"content": "On my way!"},
    )
    assert res2.status_code == 200

    # List comments returns both in chronological order
    list_res = client.get(f"/issues/{issue_id}/comments", headers=auth_headers_for(ctx["owner"]))
    assert list_res.status_code == 200
    contents = [c["content"] for c in list_res.json()]
    assert contents == ["Please check soon.", "On my way!"]


def test_comments_blocked_for_faculty_and_other_student(client, db_session):
    ctx = _seed_issue(db_session)
    issue_id = ctx["issue"].id

    faculty_res = client.post(
        f"/issues/{issue_id}/comments",
        headers=auth_headers_for(ctx["faculty"]),
        json={"content": "Faculty comment"},
    )
    assert faculty_res.status_code == 403

    other_res = client.post(
        f"/issues/{issue_id}/comments",
        headers=auth_headers_for(ctx["other_student"]),
        json={"content": "Random student comment"},
    )
    assert other_res.status_code == 403


def test_student_vote_toggle_and_status(client, db_session):
    ctx = _seed_issue(db_session)
    issue_id = ctx["issue"].id
    student_headers = auth_headers_for(ctx["owner"])

    # Initially not voted (0 total votes)
    initial = client.get(f"/issues/{issue_id}/vote", headers=student_headers)
    assert initial.status_code == 200
    assert initial.json()["voted"] is False
    assert initial.json()["total_votes"] == 0

    # First POST adds the vote
    up = client.post(f"/issues/{issue_id}/vote", headers=student_headers, json={"like": 1})
    assert up.status_code == 200
    assert up.json()["voted"] is True
    assert up.json()["total_votes"] == 1

    # Second POST removes (toggles off) the vote
    down = client.post(f"/issues/{issue_id}/vote", headers=student_headers, json={"like": 1})
    assert down.status_code == 200
    assert down.json()["voted"] is False
    assert down.json()["total_votes"] == 0


def test_non_students_cannot_vote(client, db_session):
    ctx = _seed_issue(db_session)
    issue_id = ctx["issue"].id

    for user in (ctx["staff"], ctx["admin"], ctx["faculty"]):
        res = client.post(
            f"/issues/{issue_id}/vote",
            headers=auth_headers_for(user),
            json={"like": 1},
        )
        assert res.status_code == 403


def test_audit_history_permissions(client, db_session):
    ctx = _seed_issue(db_session)
    issue_id = ctx["issue"].id

    # Owner student and admin can view audit history
    owner_res = client.get(f"/issues/{issue_id}/history", headers=auth_headers_for(ctx["owner"]))
    assert owner_res.status_code == 200
    assert owner_res.json()[0]["action"] == "Owner created issue"

    admin_res = client.get(f"/issues/{issue_id}/history", headers=auth_headers_for(ctx["admin"]))
    assert admin_res.status_code == 200
    assert len(admin_res.json()) == 1

    # Other student, staff, and faculty cannot view history
    for user in (ctx["other_student"], ctx["staff"], ctx["faculty"]):
        res = client.get(f"/issues/{issue_id}/history", headers=auth_headers_for(user))
        assert res.status_code == 403
