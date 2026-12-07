from werkzeug.datastructures import FileStorage
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile
from tests.conftest import client
import matplotlib
matplotlib.use("Agg")
from test_lc_upload import create_super_user
from app.models import Satellite, Lightcurve
from app.views.sat_view import seconds_until_safe_time


def test_seconds_until_safe_time():
    assert seconds_until_safe_time(datetime(2026, 10, 31, 0, 0, 0)) == 360
    assert seconds_until_safe_time(datetime(2026, 10, 31, 0, 5, 59)) == 1
    assert seconds_until_safe_time(datetime(2026, 10, 31, 12, 30, 15)) == 345
    assert seconds_until_safe_time(datetime(2026, 10, 31, 12, 6, 0)) == 0
    assert seconds_until_safe_time(datetime(2026, 10, 31, 12, 35, 59)) == 1


def test_satellite_selection_shows_wait_dialog(client, auth):
    create_super_user()
    auth.login("super_user", "user_pass")

    response = client.get("/sat_pas/sat_select.html")

    assert response.status_code == 200
    assert b"You can wait or cancel TLE update and RSO passes calculation" in response.data
    assert b'id="sat-wait-ok"' in response.data
    assert b'id="sat-wait-cancel"' in response.data


def test_sat_phot(client, auth):
    create_super_user()
    auth.login("super_user", "user_pass")
    response = client.get("/sat_phot.html")
    assert response.status_code == 200


def test_sat_all(client, auth):
    create_super_user()
    auth.login("super_user", "user_pass")  # Імітація входу

    # upload LC
    file1 = FileStorage(
        stream=open("tests/lc_to_upload/51511_250130_1719.phc", "rb"),
        filename="51511_250130_1719.phc",
        content_type="application/octet-stream"
    )

    # Виконуємо POST-запит до ендпоінту завантаження кривих блиску
    response = client.post(
        "/sat_phot.html",  # Замініть на правильний шлях у вашому застосунку
        data={
            "lc_file": [file1],  # Імітуємо список файлів
            "add": "1"  # Імітуємо натискання кнопки "Add"
        },
        content_type="multipart/form-data",
        follow_redirects=True
    )

    st_time = datetime.strptime('2025-01-30 17:19:41', '%Y-%m-%d %H:%M:%S')
    lc = Lightcurve.get_by_lc_start(51511, st_time)[0]
    sat = Satellite.get_by_norad(51511)
    assert lc is not None
    response = client.get(f"/sat_download_lc.html/{lc.id}")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert response.headers["Content-Disposition"].startswith("attachment;")

    response = client.get(f"/api/lightcurves/{lc.id}")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    assert response.data == client.get(f"/sat_download_lc.html/{lc.id}").data

    for identifier_type, identifier in (("norad", sat.norad), ("cospar", sat.cospar)):
        response = client.get(f"/api/lightcurves/{identifier_type}/{identifier}")
        assert response.status_code == 200
        assert response.mimetype == "application/zip"
        with ZipFile(BytesIO(response.data)) as archive:
            assert len(archive.namelist()) == sat.count_lcs()
            assert b"# NORAD" in archive.read(archive.namelist()[0])

    response = client.get(f"/sat_details.html/{sat.id}")
    assert response.status_code == 200
    assert b"Satellite NORAD=" in response.data

    # check LC plot details
    response = client.get(f"/sat_lc_plot.html/{lc.id}")
    assert response.status_code == 200
    assert b"LC start time =" in response.data
    assert b"RSO status" in response.data
    assert response.data.count(b"</html>") == 1
    assert f"lightcurve_{lc.id}.svg".encode() in response.data

    # check LSP details
    response = client.get(f"/sat_lc_period_plot.html/{lc.id}")
    assert response.status_code == 200
    assert b"Observatory=" in response.data

    # check plot ALL periods
    response = client.get(f"/sat_plot_periods.html/{sat.id}")
    assert response.status_code == 200
    assert b"Number of LCs=" in response.data
