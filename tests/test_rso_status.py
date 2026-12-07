from datetime import datetime, timedelta

from app import bcrypt
from app.models import Lightcurve, Satellite, User, db


def _create_user(sat_access):
    password = bcrypt.generate_password_hash("test-password").decode("utf-8")
    user = User(
        username="rso-user",
        password=password,
        site_name="test-site",
        site_lat=48,
        site_lon=22,
        site_elev=180,
        sat_access=sat_access,
    )
    db.session.add(user)
    db.session.commit()


def _create_lightcurve():
    satellite = Satellite(norad="12345", cospar="2020-001A", name="Test RSO")
    db.session.add(satellite)
    db.session.flush()

    start = datetime(2026, 1, 1)
    lightcurve = Lightcurve(
        sat_id=satellite.id,
        ut_start=start,
        ut_end=start + timedelta(seconds=90),
        dt=10,
        band="V",
        date_time=[start + timedelta(seconds=10 * index) for index in range(10)],
        flux=[1.0] * 10,
        mag=[12.0] * 10,
    )
    db.session.add(lightcurve)
    db.session.commit()
    return lightcurve


def test_rso_status_requires_login(client):
    response = client.get("/api/lightcurves/1/rso-status")

    assert response.status_code == 401
    assert response.json["message"] == "Authentication required. Please log in."


def test_rso_status_requires_satellite_access(client, auth):
    _create_user(sat_access=False)
    auth.login("rso-user", "test-password")

    response = client.get("/api/lightcurves/1/rso-status")

    assert response.status_code == 403
    assert response.json["message"] == "Satellite access is required."


def test_rso_status_returns_not_found_for_missing_lightcurve(client, auth, app, tmp_path):
    _create_user(sat_access=True)
    auth.login("rso-user", "test-password")
    model_path = tmp_path / "model.joblib"
    model_path.write_bytes(b"trusted test artifact")
    app.config["RSO_MODEL_PATH"] = str(model_path)

    response = client.get("/api/lightcurves/999/rso-status")

    assert response.status_code == 404
    assert response.json["message"] == "Light curve not found"


def test_rso_status_returns_unavailable_without_model(client, auth, app, tmp_path):
    _create_user(sat_access=True)
    lightcurve = _create_lightcurve()
    app.config["RSO_MODEL_PATH"] = str(tmp_path / "missing-model.joblib")
    auth.login("rso-user", "test-password")

    response = client.get(f"/api/lightcurves/{lightcurve.id}/rso-status")

    assert response.status_code == 503
    assert response.json["message"] == "RSO status service is not configured."


def test_rso_status_returns_unavailable_without_inference_package(
    client, auth, app, tmp_path, monkeypatch
):
    _create_user(sat_access=True)
    lightcurve = _create_lightcurve()
    model_path = tmp_path / "model.joblib"
    model_path.write_bytes(b"trusted test artifact")
    app.config["RSO_MODEL_PATH"] = str(model_path)

    def missing_package(*_args):
        raise ModuleNotFoundError("satellite_lc_ml")

    monkeypatch.setattr("app.api.lightcurves._predict_rso_status", missing_package)
    auth.login("rso-user", "test-password")

    response = client.get(f"/api/lightcurves/{lightcurve.id}/rso-status")

    assert response.status_code == 503
    assert response.json["message"] == "RSO status service is not configured."


def test_rso_status_returns_prediction(client, auth, app, tmp_path, monkeypatch):
    _create_user(sat_access=True)
    lightcurve = _create_lightcurve()
    model_path = tmp_path / "model.joblib"
    model_path.write_bytes(b"trusted test artifact")
    app.config["RSO_MODEL_PATH"] = str(model_path)

    prediction = {
        "predicted_state": "Rotating",
        "state_probabilities_percent": {"Stable": 10.0, "Rotating": 90.0},
        "conditional_predictions": {"spin_period_s": {"estimate": 12.5, "unit": "s"}},
        "probability_note": "Scores are not calibrated.",
    }

    def fake_predict(lightcurve_arg, model_path_arg):
        assert lightcurve_arg.id == lightcurve.id
        assert model_path_arg == model_path
        return prediction

    monkeypatch.setattr("app.api.lightcurves._predict_rso_status", fake_predict)
    auth.login("rso-user", "test-password")

    response = client.get(f"/api/lightcurves/{lightcurve.id}/rso-status")

    assert response.status_code == 200
    assert response.json == {"lightcurve_id": lightcurve.id, **prediction}
