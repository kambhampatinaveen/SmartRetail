from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decode_access_token, hash_password
from app.models.analytics import AuditLog
from app.models.enums import UserRole
from app.models.shop import Shop
from app.models.user import User


def _make_shop(db: Session, name: str, slug: str) -> Shop:
    shop = Shop(
        name=name,
        slug=slug,
        phone="9876543210",
        address_line1="123 Main St",
        city="Kakinada",
        state="Andhra Pradesh",
        pincode="533001",
        is_active=True,
    )
    db.add(shop)
    db.flush()
    return shop


def _seed_user(
    db: Session,
    name: str,
    email: str,
    password: str,
    role: UserRole,
    shop_id: int | None = None,
    must_change_password: bool = False,
) -> User:
    user = User(
        full_name=name,
        email=email.lower(),
        phone="9876543210",
        password_hash=hash_password(password),
        role=role,
        shop_id=shop_id,
        must_change_password=must_change_password,
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_generic_register_and_manager_register_removed(client: TestClient) -> None:
    generic = client.post(
        "/api/auth/register",
        json={"name": "Nope", "email": "nope@example.com", "password": "Password123!"},
    )
    assert generic.status_code in (404, 405)

    mgr_reg = client.post(
        "/api/auth/register/manager",
        json={
            "full_name": "Blocked Owner",
            "email": "blocked.owner@example.com",
            "phone": "9876543210",
            "password": "Password123",
            "confirm_password": "Password123",
            "shop_name": "Unauthorized Shop",
            "shop_phone": "9876543211",
            "address_line1": "12 Gandhi Road",
            "city": "Kakinada",
            "state": "Andhra Pradesh",
            "pincode": "533001",
        },
    )
    assert mgr_reg.status_code == 404


def test_default_manager_login(client: TestClient) -> None:
    resp = _login(client, settings.DEFAULT_MANAGER_EMAIL, settings.DEFAULT_MANAGER_PASSWORD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["user"]["role"] == "manager"
    assert data["user"]["email"] == settings.DEFAULT_MANAGER_EMAIL.lower()
    assert data["user"]["must_change_password"] is False
    assert data["user"]["shop_name"] == settings.STORE_NAME
    assert data["user"]["shop_slug"] == settings.STORE_SLUG


def test_register_customer_ignores_client_role_and_returns_token(
    client: TestClient, db_session: Session
) -> None:
    response = client.post(
        "/api/auth/register/customer",
        json={
            "full_name": "Jane Customer",
            "email": "Jane@Example.com",
            "phone": "9876543210",
            "password": "Password123",
            "confirm_password": "Password123",
            "role": "manager",  # Must be ignored
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "jane@example.com"
    assert data["user"]["role"] == "customer"
    assert data["user"]["shop_id"] is None
    assert "password_hash" not in data["user"]

    stored = db_session.scalar(select(User).where(User.email == "jane@example.com"))
    assert stored is not None
    assert stored.role == UserRole.CUSTOMER
    assert stored.shop_id is None


def test_register_customer_validation_errors(client: TestClient) -> None:
    bad_pw = client.post(
        "/api/auth/register/customer",
        json={
            "full_name": "Weak Pw",
            "email": "weak@example.com",
            "phone": "9876543210",
            "password": "onlyletters",
            "confirm_password": "onlyletters",
        },
    )
    assert bad_pw.status_code == 422
    assert "password" in bad_pw.json().get("errors", {})

    mismatch = client.post(
        "/api/auth/register/customer",
        json={
            "full_name": "Mismatch",
            "email": "mis@example.com",
            "phone": "9876543210",
            "password": "Password123",
            "confirm_password": "Password456",
        },
    )
    assert mismatch.status_code == 422


def test_login_case_insensitive_and_logs_audit(
    client: TestClient, db_session: Session
) -> None:
    user = _seed_user(
        db_session,
        name="Sam Shopper",
        email="sam@example.com",
        password="Password123",
        role=UserRole.CUSTOMER,
    )

    response = _login(client, "SAM@EXAMPLE.COM", "Password123")
    assert response.status_code == 200
    data = response.json()
    decoded = decode_access_token(data["access_token"])
    assert decoded["sub"] == str(user.id)
    assert decoded["role"] == "customer"

    audit_entry = db_session.scalar(
        select(AuditLog).where(
            AuditLog.actor_id == user.id,
            AuditLog.action == "auth.login",
        )
    )
    assert audit_entry is not None


def test_login_wrong_password_and_missing_token_return_401(
    client: TestClient, db_session: Session
) -> None:
    _seed_user(
        db_session,
        name="Sam Wrong",
        email="sam.wrong@example.com",
        password="Password123",
        role=UserRole.CUSTOMER,
    )
    assert _login(client, "sam.wrong@example.com", "WrongPass1").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer bad"}).status_code == 401


def test_manager_creates_employee_with_forced_password_change(
    client: TestClient, db_session: Session
) -> None:
    shop = _make_shop(db_session, "Auth Shop", "auth-shop")
    manager = _seed_user(
        db_session, "Store Manager", "mgr.auth@example.com", "Password123", UserRole.MANAGER, shop.id
    )
    mgr_token = _login(client, "mgr.auth@example.com", "Password123").json()["access_token"]

    create_resp = client.post(
        "/api/employees",
        json={
            "full_name": "Floor Employee",
            "email": "emp.auth@example.com",
            "phone": "9876543215",
            "password": "TempPassword1",
        },
        headers={"Authorization": f"Bearer {mgr_token}"},
    )
    assert create_resp.status_code == 201
    emp = create_resp.json()
    assert emp["role"] == "employee"
    assert emp["must_change_password"] is True
    assert emp["shop_id"] == shop.id

    emp_login = _login(client, "emp.auth@example.com", "TempPassword1").json()
    assert emp_login["user"]["must_change_password"] is True
    emp_headers = {"Authorization": f"Bearer {emp_login['access_token']}"}

    # Change password clears flag
    change_resp = client.post(
        "/api/auth/change-password",
        json={
            "current_password": "TempPassword1",
            "new_password": "NewPassword9",
            "confirm_password": "NewPassword9",
        },
        headers=emp_headers,
    )
    assert change_resp.status_code == 200
    assert change_resp.json()["must_change_password"] is False

    # Employee blocked from manager endpoint
    assert (
        client.post(
            "/api/employees",
            json={
                "full_name": "Blocked Hire",
                "email": "blk@example.com",
                "phone": "9876543219",
                "password": "Password123",
            },
            headers=emp_headers,
        ).status_code
        == 403
    )
    assert manager.id is not None
