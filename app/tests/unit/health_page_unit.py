import pytest


@pytest.mark.parametrize(
    ("uri", "expected_text"),
    [
        ("статус-сервера", "сервер работает"),
        ("статус-сервера/", "сервер работает"),
        ("/health", "OK"),
        ("/health/", "OK"),
    ],
)
async def test_health_check(aclient, status_code, uri, expected_text):
    response = await aclient.get(uri)
    assert response.status_code == status_code.HTTP_200_OK
    assert response.text == expected_text


def test_status_url_reverse(url_for, live_server):
    assert url_for("status") == (live_server.url / "статус-сервера").human_repr()


def test_health_url_reverse(url_for, live_server):
    assert url_for("health") == str(live_server.url / "health")
