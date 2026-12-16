from app.models import Student, StudentStatus, User


def test_login_ok_and_me(client, as_):
    r = client.get("/api/me", headers=as_("miriam"))
    assert r.status_code == 200
    assert "coordinator" in r.json()["roles"]


def test_login_wrong_password(client):
    r = client.post("/api/auth/login", json={"username": "miriam", "password": "nope"})
    assert r.status_code == 401


def test_graduate_cannot_login_and_sees_phone(client, db):
    grad = db.query(Student).filter_by(status=StudentStatus.graduate).first()
    u = db.query(User).filter_by(student_id=grad.id).one()
    from app.seed import PASSWORD
    r = client.post("/api/auth/login", json={"username": u.username, "password": PASSWORD})
    assert r.status_code == 403
    assert "מזכירות" in r.json()["detail"] or any(ch.isdigit() for ch in r.json()["detail"])


def test_role_permissions(client, as_):
    # תלמידה לא רואה מסכי צוות
    assert client.get("/api/debts", headers=as_("talmida")).status_code == 403
    # מרכזת לא מנהלת משתמשות
    assert client.get("/api/admin/users", headers=as_("miriam")).status_code == 403
    # מזכירת-על כן
    assert client.get("/api/admin/users", headers=as_("rivka")).status_code == 200
    # הנהלה: צפייה בלוח, אך לא יצירת אירוע
    assert client.get("/api/board?start=2026-01-01&end=2027-12-31", headers=as_("hanhala")).status_code == 200
    assert client.post("/api/events", headers=as_("hanhala"), json={}).status_code in (403, 422)
