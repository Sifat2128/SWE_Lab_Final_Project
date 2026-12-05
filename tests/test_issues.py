"""Easy-to-read tests for creating, listing, updating, and resolving campus issues."""

from app import models
from tests.conftest import auth_headers_for, make_user


def test_create_issue_requires_login(client):
    response = client.post(
        "/issues/create",
        json={
            "title": "Broken fan",
            "description": "Ceiling fan in Room 204 is not spinning",
            "category": "electricity",
            "priority": "high",
        },
    )
    assert response.status_code == 401


def test_student_creates_issue_and_assigns_least_busy_staff(client, db_session):
    # Arrange: 1 student and 2 staff members (Staff B has fewer jobs)
    student = make_user(db_session, "Student A", "sa@campus.edu", models.UserRole.STUDENT)
    staff_a = make_user(db_session, "Staff A", "staffa@campus.edu", models.UserRole.STAFF)
    staff_b = make_user(db_session, "Staff B", "staffb@campus.edu", models.UserRole.STAFF)

    db_session.query(models.Staffs).filter_by(user_id=staff_a.id).update({"total_jobs": 5})
    db_session.commit()

    # Act: student creates an issue
    response = client.post(
        "/issues/create",
        headers=auth_headers_for(student),
        json={
            "title": "WiFi is down",
            "description": "No WiFi in Library 2nd floor",
            "category": "internet",
            "priority": "urgent",
        },
    )

    # Assert: issue created, assigned to Staff B, and Staff B job count increased to 1
    assert response.status_code == 201
    created_issue = db_session.query(models.Issue).first()
    assert created_issue is not None
    assert created_issue.assigned_employee_id == staff_b.id
    assert created_issue.status == models.Status.OPEN

    refreshed_staff_b = db_session.query(models.Staffs).filter_by(user_id=staff_b.id).first()
    assert refreshed_staff_b.total_jobs == 1

    logs = db_session.query(models.AuditLog).filter_by(issue_id=created_issue.id).all()
    assert len(logs) == 2


def test_non_student_cannot_create_issue(client, db_session):
    staff = make_user(db_session, "Staff", "st@campus.edu", models.UserRole.STAFF)
    faculty = make_user(db_session, "Faculty", "fac@campus.edu", models.UserRole.FACULTY)
    admin = make_user(db_session, "Admin", "adm@campus.edu", models.UserRole.ADMIN)

    payload = {
        "title": "Water leak",
        "description": "Pipe leaking",
        "category": "water",
        "priority": "medium",
    }

    for user in (staff, faculty, admin):
        res = client.post("/issues/create", headers=auth_headers_for(user), json=payload)
        assert res.status_code == 403


def test_create_issue_without_any_staff_returns_404(client, db_session):
    student = make_user(db_session, "Solo Student", "solo@campus.edu", models.UserRole.STUDENT)

    res = client.post(
        "/issues/create",
        headers=auth_headers_for(student),
        json={
            "title": "Broken chair",
            "description": "Room 101 chair leg broken",
            "category": "classroom",
            "priority": "low",
        },
    )

    assert res.status_code == 404
    assert res.json()["detail"] == "Staff not found"


def test_list_issues_search_filter_and_pagination(client, db_session):
    # Arrange: seed two different issues
    student = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)
    staff = make_user(db_session, "Staff", "st@campus.edu", models.UserRole.STAFF)

    db_session.add_all(
        [
            models.Issue(
                title="Hostel tap broken",
                description="Bathroom tap leaks continuously",
                category=models.Category.WATER,
                priority=models.Priority.HIGH,
                status=models.Status.OPEN,
                user_id=student.id,
                assigned_employee_id=staff.id,
            ),
            models.Issue(
                title="Projector blurry",
                description="Lab 3 projector out of focus",
                category=models.Category.EQUIPMENT,
                priority=models.Priority.LOW,
                status=models.Status.RESOLVED,
                user_id=student.id,
                assigned_employee_id=staff.id,
            ),
        ]
    )
    db_session.commit()

    headers = auth_headers_for(student)

    # Search by keyword
    res_search = client.get("/issues/?search=Hostel", headers=headers)
    assert res_search.status_code == 200
    assert res_search.json()["total"] == 1
    assert res_search.json()["data"][0]["title"] == "Hostel tap broken"

    # Filter by status and category
    res_filter = client.get("/issues/?status=resolved&category=equipment", headers=headers)
    assert res_filter.status_code == 200
    assert res_filter.json()["total"] == 1
    assert res_filter.json()["data"][0]["title"] == "Projector blurry"

    # Pagination limit
    res_page = client.get("/issues/?skip=0&limit=1", headers=headers)
    assert res_page.status_code == 200
    assert res_page.json()["total"] == 2
    assert len(res_page.json()["data"]) == 1


def test_get_single_issue_permissions(client, db_session):
    owner = make_user(db_session, "Owner", "owner@campus.edu", models.UserRole.STUDENT)
    other_student = make_user(db_session, "Other", "other@campus.edu", models.UserRole.STUDENT)
    assigned_staff = make_user(db_session, "Staff1", "s1@campus.edu", models.UserRole.STAFF)
    other_staff = make_user(db_session, "Staff2", "s2@campus.edu", models.UserRole.STAFF)
    admin = make_user(db_session, "Admin", "admin@campus.edu", models.UserRole.ADMIN)

    issue = models.Issue(
        title="Dark hallway",
        description="Light bulb fused",
        category=models.Category.ELECTRICITY,
        priority=models.Priority.MEDIUM,
        status=models.Status.OPEN,
        user_id=owner.id,
        assigned_employee_id=assigned_staff.id,
    )
    db_session.add(issue)
    db_session.commit()
    db_session.refresh(issue)

    # Allowed users
    assert client.get(f"/issues/{issue.id}", headers=auth_headers_for(owner)).status_code == 200
    assert client.get(f"/issues/{issue.id}", headers=auth_headers_for(assigned_staff)).status_code == 200
    assert client.get(f"/issues/{issue.id}", headers=auth_headers_for(admin)).status_code == 200

    # Forbidden users
    assert client.get(f"/issues/{issue.id}", headers=auth_headers_for(other_student)).status_code == 403
    assert client.get(f"/issues/{issue.id}", headers=auth_headers_for(other_staff)).status_code == 403

    # Missing issue
    assert client.get("/issues/9999", headers=auth_headers_for(admin)).status_code == 404


def test_update_issue_rules(client, db_session):
    student = make_user(db_session, "Stu", "stu@campus.edu", models.UserRole.STUDENT)
    staff = make_user(db_session, "Stf", "stf@campus.edu", models.UserRole.STAFF)
    admin = make_user(db_session, "Adm", "adm@campus.edu", models.UserRole.ADMIN)

    issue = models.Issue(
        title="Old Title",
        description="Old description",
        category=models.Category.OTHER,
        priority=models.Priority.LOW,
        status=models.Status.OPEN,
        user_id=student.id,
        assigned_employee_id=staff.id,
    )
    db_session.add(issue)
    db_session.commit()
    db_session.refresh(issue)

    # Student can edit while OPEN
    edit_res = client.patch(
        f"/issues/{issue.id}",
        headers=auth_headers_for(student),
        json={"title": "Updated Title", "priority": "high"},
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["title"] == "Updated Title"
    assert edit_res.json()["priority"] == "high"

    # Staff is never allowed to edit
    staff_edit = client.patch(
        f"/issues/{issue.id}",
        headers=auth_headers_for(staff),
        json={"title": "Staff Change"},
    )
    assert staff_edit.status_code == 403

    # Once IN_PROGRESS, student cannot edit, but admin still can
    issue.status = models.Status.IN_PROGRESS
    db_session.commit()

    blocked_edit = client.patch(
        f"/issues/{issue.id}",
        headers=auth_headers_for(student),
        json={"title": "Too Late"},
    )
    assert blocked_edit.status_code == 403

    admin_edit = client.patch(
        f"/issues/{issue.id}",
        headers=auth_headers_for(admin),
        json={"title": "Admin Updated"},
    )
    assert admin_edit.status_code == 200
    assert admin_edit.json()["title"] == "Admin Updated"


def test_full_issue_lifecycle_open_to_closed(client, db_session):
    # Arrange: create student & staff, then create an issue via API
    student = make_user(db_session, "Student", "stu@campus.edu", models.UserRole.STUDENT)
    staff = make_user(db_session, "Staff", "stf@campus.edu", models.UserRole.STAFF)
    other_staff = make_user(db_session, "OtherStaff", "stf2@campus.edu", models.UserRole.STAFF)

    student_headers = auth_headers_for(student)
    staff_headers = auth_headers_for(staff)

    client.post(
        "/issues/create",
        headers=student_headers,
        json={
            "title": "AC not cooling",
            "description": "Room 302 AC blowing warm air",
            "category": "electricity",
            "priority": "high",
        },
    )
    issue_id = client.get("/issues/", headers=student_headers).json()["data"][0]["id"]

    # Wrong staff cannot start
    assert client.post(f"/issues/{issue_id}/start", headers=auth_headers_for(other_staff)).status_code == 403

    # Student cannot close before it is resolved
    assert client.post(f"/issues/{issue_id}/close", headers=student_headers).status_code == 403

    # 1. Assigned staff starts work: OPEN -> IN_PROGRESS
    start_res = client.post(f"/issues/{issue_id}/start", headers=staff_headers)
    assert start_res.status_code == 202
    assert start_res.json()["status"] == "in_progress"

    # 2. Assigned staff resolves work: IN_PROGRESS -> RESOLVED (and total_jobs goes 1 -> 0)
    resolve_res = client.post(f"/issues/{issue_id}/resolve", headers=staff_headers)
    assert resolve_res.status_code == 202
    assert client.get(f"/issues/{issue_id}", headers=student_headers).json()["status"] == "resolved"

    staff_row = db_session.query(models.Staffs).filter_by(user_id=staff.id).first()
    assert staff_row.total_jobs == 0

    # Resolving again when already RESOLVED is forbidden
    assert client.post(f"/issues/{issue_id}/resolve", headers=staff_headers).status_code == 403

    # 3. Owner student closes the resolved issue: RESOLVED -> CLOSED
    close_res = client.post(f"/issues/{issue_id}/close", headers=student_headers)
    assert close_res.status_code == 202
    assert close_res.json()["status"] == "closed"
