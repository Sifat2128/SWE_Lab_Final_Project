"""Easy-to-read tests for registration, email verification, login, and password reset."""

from app import models, oAuth
from app.config import settings
from tests.conftest import make_user


def test_health_check_endpoint(client):
    # Act: call the root endpoint
    response = client.get("/")

    # Assert: API responds with running message
    assert response.status_code == 200
    assert response.json() == {"message": "CampusFix is running"}


def test_register_student_success(client):
    # Act: register a new student
    response = client.post(
        "/auth/register",
        json={
            "name": "Alice Student",
            "email": "alice@campus.edu",
            "password": "password123",
            "role": "student",
        },
    )

    # Assert: account is created, unverified at first
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Alice Student"
    assert data["role"] == "student"
    assert data["is_verified"] is False


def test_register_staff_creates_staff_profile(client, db_session):
    # Act: register a staff member
    response = client.post(
        "/auth/register",
        json={
            "name": "Bob Staff",
            "email": "bob@campus.edu",
            "password": "password123",
            "role": "staff",
        },
    )

    # Assert: staff user + matching row in `staff` table exist
    assert response.status_code == 200
    user_id = response.json()["id"]
    staff_row = db_session.query(models.Staffs).filter_by(user_id=user_id).first()
    assert staff_row is not None
    assert staff_row.name == "Bob Staff"
    assert staff_row.total_jobs == 0


def test_register_duplicate_email_returns_409(client):
    payload = {
        "name": "Alice",
        "email": "dup@campus.edu",
        "password": "password123",
        "role": "student",
    }
    first = client.post("/auth/register", json=payload)
    assert first.status_code == 200

    # Act: register again with the same email
    second = client.post("/auth/register", json=payload)

    # Assert: rejected with 409 Conflict
    assert second.status_code == 409
    assert second.json()["detail"] == "A user with this email already exists"


def test_register_admin_rejects_unlisted_email(client, monkeypatch):
    # Allow only this specific email to register as admin
    monkeypatch.setattr(settings, "admin_one", "official_admin1@campus.edu")
    monkeypatch.setattr(settings, "admin_two", "official_admin2@campus.edu")

    response = client.post(
        "/auth/register",
        json={
            "name": "Fake Admin",
            "email": "not_allowed@campus.edu",
            "password": "password123",
            "role": "admin",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "This info is not related to the Admin"


def test_register_admin_allows_whitelisted_email(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "admin_one", "official_admin1@campus.edu")

    response = client.post(
        "/auth/register",
        json={
            "name": "Real Admin",
            "email": "official_admin1@campus.edu",
            "password": "password123",
            "role": "admin",
        },
    )

    assert response.status_code == 200
    admin_row = db_session.query(models.Admin).filter_by(user_id=response.json()["id"]).first()
    assert admin_row is not None
    assert admin_row.name == "Real Admin"


def test_verify_email_and_login_flow(client):
    # 1. Register user (starts unverified)
    client.post(
        "/auth/register",
        json={
            "name": "Nadia",
            "email": "nadia@campus.edu",
            "password": "password123",
            "role": "student",
        },
    )

    # 2. Login before verification should be blocked (403)
    blocked_login = client.post(
        "/auth/login",
        json={
            "email": "nadia@campus.edu",
            "password": "password123",
            "role": "student",
        },
    )
    assert blocked_login.status_code == 403

    # 3. Verify email using verification token
    token = oAuth.create_verification_token("nadia@campus.edu")
    verify_res = client.get(f"/auth/verify?token={token}")
    assert verify_res.status_code == 200
    assert "Email Verified Successfully" in verify_res.text

    # 4. Visiting verify link again shows "Already Verified"
    verify_again = client.get(f"/auth/verify?token={token}")
    assert verify_again.status_code == 200
    assert "Already Verified" in verify_again.text

    # 5. Now login succeeds and returns a Bearer token
    ok_login = client.post(
        "/auth/login",
        json={
            "email": "nadia@campus.edu",
            "password": "password123",
            "role": "student",
        },
    )
    assert ok_login.status_code == 202
    assert ok_login.json()["token_type"] == "Bearer"
    assert ok_login.json()["access_token"]


def test_verify_email_invalid_token_returns_400(client):
    response = client.get("/auth/verify?token=bad.token.value")
    assert response.status_code == 400
    assert "Invalid or Expired Link" in response.text


def test_login_failure_cases(client, db_session):
    make_user(db_session, "Tariq", "tariq@campus.edu", models.UserRole.STUDENT, password="password123")

    # Wrong email -> 404
    res_missing = client.post(
        "/auth/login",
        json={"email": "nobody@campus.edu", "password": "password123", "role": "student"},
    )
    assert res_missing.status_code == 404

    # Wrong password -> 401
    res_bad_pw = client.post(
        "/auth/login",
        json={"email": "tariq@campus.edu", "password": "wrongpassword", "role": "student"},
    )
    assert res_bad_pw.status_code == 401

    # Wrong role -> 404
    res_bad_role = client.post(
        "/auth/login",
        json={"email": "tariq@campus.edu", "password": "password123", "role": "staff"},
    )
    assert res_bad_role.status_code == 404


def test_forgot_and_reset_password_flow(client, db_session):
    make_user(db_session, "Rafi", "rafi@campus.edu", models.UserRole.STUDENT, password="oldpassword")

    # Request password reset
    forget_res = client.post("/auth/forget?email=rafi@campus.edu")
    assert forget_res.status_code == 200
    assert forget_res.json() == {"message": "Forget Token Sent"}

    # Reset password with a valid reset token
    reset_token = oAuth.create_forget_token("rafi@campus.edu")
    reset_res = client.post(
        f"/auth/reset-password?token={reset_token}",
        json={"password": "newpassword123"},
    )
    assert reset_res.status_code == 200

    # Login with new password succeeds
    login_res = client.post(
        "/auth/login",
        json={"email": "rafi@campus.edu", "password": "newpassword123", "role": "student"},
    )
    assert login_res.status_code == 202


def test_reset_password_invalid_token_returns_401(client):
    res = client.post(
        "/auth/reset-password?token=invalid-token",
        json={"password": "newpassword123"},
    )
    assert res.status_code == 401
