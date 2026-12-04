import json
import threading
import time

import pytest

from lambda_functions.v1.functions.lpa.app.api import handlers
from lambda_functions.v1.functions.lpa.app.opg_sirius_service import sirius_handler
from lambda_functions.v1.tests.helpers import load_data

STATUSES_URL = "/v1/lpa-online-tool/lpas/statuses"

FOUND_ID = "A39721583862"  # pragma: allowlist secret
DELETED_ID = "A39721583867"  # pragma: allowlist secret
NOT_FOUND_ID = "A10000000001"  # pragma: allowlist secret
SIRIUS_ERROR_ID = "A10000000002"  # pragma: allowlist secret
SLOW_ID = "A10000000003"  # pragma: allowlist secret
MALFORMED_ID = "A10000000004"  # pragma: allowlist secret
TEST_IDS = [FOUND_ID, DELETED_ID, NOT_FOUND_ID, SIRIUS_ERROR_ID, SLOW_ID, MALFORMED_ID]


def sirius_lpa(online_tool_id):
    for lpa in load_data("lpa_online_tool_successful_response.json", as_json=False)[
        "lpa"
    ]:
        if lpa["onlineLpaId"] == online_tool_id:
            return lpa


@pytest.fixture(autouse=True)
def clear_test_cache_entries(cache):
    for online_tool_id in TEST_IDS:
        for status in [200, 410]:
            cache.delete(f"opg-data-lpa-local-{online_tool_id}-{status}")


@pytest.fixture
def slow_lookup_released():
    released = threading.Event()
    yield released
    released.set()


@pytest.fixture
def fake_sirius(monkeypatch, slow_lookup_released):
    def fake_get_data_from_sirius(self, url, method, data=None):
        online_tool_id = url.split("=")[1]
        if online_tool_id == FOUND_ID:
            return 200, [sirius_lpa(FOUND_ID)]
        if online_tool_id == DELETED_ID:
            return 410, {"detail": f"LPA with uid {DELETED_ID} has been deleted"}
        if online_tool_id == SIRIUS_ERROR_ID:
            return 500, "Unable to send request to Sirius, details: timed out"
        if online_tool_id == MALFORMED_ID:
            return 200, [{"onlineLpaId": MALFORMED_ID}]
        if online_tool_id == SLOW_ID:
            slow_lookup_released.wait(timeout=10)
            return 200, [sirius_lpa(FOUND_ID)]
        return 200, []

    monkeypatch.setattr(
        sirius_handler.SiriusService, "_get_data_from_sirius", fake_get_data_from_sirius
    )


@pytest.fixture
def health_checks(monkeypatch):
    calls = []

    def fake_check_sirius_available(self):
        calls.append(1)
        return True

    monkeypatch.setattr(
        sirius_handler.SiriusService,
        "check_sirius_available",
        fake_check_sirius_available,
    )
    return calls


def test_returns_a_status_per_id(test_server, mock_environ, fake_sirius, health_checks):
    response = test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, DELETED_ID, NOT_FOUND_ID]},
        environ_base=mock_environ,
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body.keys() == {FOUND_ID, DELETED_ID, NOT_FOUND_ID}
    assert body[FOUND_ID]["code"] == 200
    assert body[FOUND_ID]["lpa"]["onlineLpaId"] == FOUND_ID
    assert body[DELETED_ID] == {"code": 410}
    assert body[NOT_FOUND_ID] == {"code": 404}


def test_lpa_matches_single_route_response(
    test_server, mock_environ, fake_sirius, health_checks
):
    single = test_server.get(
        f"/v1/lpa-online-tool/lpas/{FOUND_ID}", environ_base=mock_environ
    )
    bulk = test_server.post(
        STATUSES_URL, json={"ids": [FOUND_ID]}, environ_base=mock_environ
    )

    assert bulk.get_json()[FOUND_ID]["lpa"] == single.get_json()


def test_duplicate_ids_return_one_entry(
    test_server, mock_environ, fake_sirius, health_checks
):
    response = test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, FOUND_ID, DELETED_ID]},
        environ_base=mock_environ,
    )

    assert response.status_code == 200
    assert response.get_json().keys() == {FOUND_ID, DELETED_ID}


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"ids": []},
        {"ids": "A39721583862"},  # pragma: allowlist secret
        {"ids": ["B39721583862"]},  # pragma: allowlist secret
        {"ids": [FOUND_ID, "A123"]},
        {"ids": [FOUND_ID, 39721583862]},
        {"ids": [f"A{n:011d}" for n in range(51)]},
    ],
)
def test_invalid_body_returns_400(
    test_server, mock_environ, fake_sirius, health_checks, body
):
    response = test_server.post(STATUSES_URL, json=body, environ_base=mock_environ)

    assert response.status_code == 400
    assert health_checks == []


def test_fifty_ids_are_accepted(test_server, mock_environ, fake_sirius, health_checks):
    ids = [f"A{n:011d}" for n in range(50)]

    response = test_server.post(
        STATUSES_URL, json={"ids": ids}, environ_base=mock_environ
    )

    assert response.status_code == 200
    assert len(response.get_json()) == 50


def test_health_check_runs_once_per_request(
    test_server, mock_environ, fake_sirius, health_checks
):
    test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, DELETED_ID, NOT_FOUND_ID]},
        environ_base=mock_environ,
    )

    assert len(health_checks) == 1


def test_found_and_deleted_lpas_are_cached(
    test_server, mock_environ, cache, fake_sirius, health_checks
):
    test_server.post(
        STATUSES_URL, json={"ids": [FOUND_ID, DELETED_ID]}, environ_base=mock_environ
    )

    assert json.loads(cache.get(f"opg-data-lpa-local-{FOUND_ID}-200")) == [
        sirius_lpa(FOUND_ID)
    ]
    assert cache.exists(f"opg-data-lpa-local-{DELETED_ID}-410") == 1


def test_sirius_error_returns_503_for_that_id_only(
    test_server, mock_environ, fake_sirius, health_checks
):
    response = test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, SIRIUS_ERROR_ID]},
        environ_base=mock_environ,
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body[FOUND_ID]["code"] == 200
    assert body[SIRIUS_ERROR_ID] == {"code": 503}


def test_unformattable_sirius_response_returns_503_for_that_id_only(
    test_server, mock_environ, fake_sirius, health_checks
):
    response = test_server.post(
        STATUSES_URL, json={"ids": [FOUND_ID, MALFORMED_ID]}, environ_base=mock_environ
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body[FOUND_ID]["code"] == 200
    assert body[MALFORMED_ID] == {"code": 503}


def test_sirius_down_answers_from_cache(
    monkeypatch,
    test_server,
    mock_environ,
    cache,
    fake_sirius,
    patched_send_request_to_sirius_unavailable,
):
    cache.set(f"opg-data-lpa-local-{FOUND_ID}-200", json.dumps([sirius_lpa(FOUND_ID)]))
    cache.set(f"opg-data-lpa-local-{DELETED_ID}-410", json.dumps({"detail": "deleted"}))

    def sirius_must_not_be_called(*args, **kwargs):
        raise AssertionError("Sirius called while unavailable")

    monkeypatch.setattr(
        sirius_handler.SiriusService, "_get_data_from_sirius", sirius_must_not_be_called
    )

    response = test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, DELETED_ID, NOT_FOUND_ID]},
        environ_base=mock_environ,
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body[FOUND_ID]["code"] == 200
    assert body[FOUND_ID]["lpa"]["onlineLpaId"] == FOUND_ID
    assert body[DELETED_ID] == {"code": 410}
    assert body[NOT_FOUND_ID] == {"code": 503}


def test_sirius_down_without_cache_returns_503_per_id(
    test_server_no_cache,
    mock_environ,
    cache,
    fake_sirius,
    patched_send_request_to_sirius_unavailable,
):
    cache.set(f"opg-data-lpa-local-{FOUND_ID}-200", json.dumps([sirius_lpa(FOUND_ID)]))

    response = test_server_no_cache.post(
        STATUSES_URL, json={"ids": [FOUND_ID, DELETED_ID]}, environ_base=mock_environ
    )

    assert response.status_code == 200
    assert response.get_json() == {FOUND_ID: {"code": 503}, DELETED_ID: {"code": 503}}


def test_lookup_past_deadline_returns_503_for_that_id_only(
    monkeypatch, test_server, mock_environ, fake_sirius, health_checks
):
    monkeypatch.setattr(handlers, "STATUSES_DEADLINE_SECONDS", 0.5)

    started = time.monotonic()
    response = test_server.post(
        STATUSES_URL,
        json={"ids": [FOUND_ID, SLOW_ID, DELETED_ID]},
        environ_base=mock_environ,
    )
    duration = time.monotonic() - started

    assert response.status_code == 200
    body = response.get_json()
    assert body[SLOW_ID] == {"code": 503}
    assert body[FOUND_ID]["code"] == 200
    assert body[DELETED_ID] == {"code": 410}
    assert 0.5 <= duration < 2
