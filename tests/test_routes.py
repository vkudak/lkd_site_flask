from tests.conftest import client
import matplotlib
matplotlib.use("Agg")


def test_home_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"laboratory of space research" in response.data.lower()
    assert b"main research areas" in response.data.lower()
    assert b"<summary>research</summary>" in response.data.lower()
    assert b"rso photometry db" in response.data.lower()
    assert b"rso observation" in response.data.lower()
    assert b"excursion forecast" in response.data.lower()
    assert b"log in" in response.data.lower()
    assert b"class=\"research-card\"" in response.data.lower()

def test_about_page(client):
    response = client.get("/about.html")
    assert response.status_code == 200
    assert b"instruments" in response.data.lower()

def test_contact_page(client):
    response = client.get("/contact.html")
    assert response.status_code == 200
    assert b"contact:" in response.data.lower()

def test_404_page(client):
    response = client.get("/nonexistent_page")
    assert response.status_code == 404
