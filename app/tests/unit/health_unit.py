import pytest


@pytest.mark.anyio
@pytest.mark.parametrize("uri", ["статус-сервера", "статус-сервера/"])
async def test_health_check(aclient, status_code, uri):
    response = await aclient.get(uri)
    assert response.status_code == status_code.HTTP_200_OK
    assert response.text == "сервер работает"


@pytest.mark.anyio
@pytest.mark.parametrize("uri", ["/health", "/health/"])
async def test_health_check(aclient, status_code, uri):
    response = await aclient.get(uri)
    assert response.status_code == status_code.HTTP_200_OK
    assert response.text == "OK"


def test_status_url_reverse(url_for, live_server):
    assert url_for("status") == (live_server.url / "статус-сервера").human_repr()


def test_health_url_reverse(url_for, live_server):
    assert url_for("health") == str(live_server.url / "health")
