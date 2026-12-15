import pytest

from lambda_functions.v1.functions.lpa.app.opg_sirius_service import sirius_handler
from pact import match

import json

def test_lpa_online_tool_statuses_route(
    monkeypatch,
    test_server_no_cache,
    patched_send_request_to_sirius,
    mock_environ,
):
    monkeypatch.setattr(
        sirius_handler.SiriusService,
        "check_sirius_available",
        lambda x: True,
    )

    response = test_server_no_cache.post(
        f"/v1/lpa-online-tool/lpa-statuses",
        method="POST",
        content_type="application/json",
        data='{"lpa-online-tool-ids":["A39721583862"]}',
        environ_base=mock_environ
    )
    assert response.status_code == 200


def test_lpa_online_tool_statuses_pact(
    monkeypatch,
    app,
    pact,
    cache,
    mock_environ,
):
    monkeypatch.setattr(
        sirius_handler.SiriusService,
        "check_sirius_available",
        lambda x: True,
    )

    # expected = match.each_like(
    #     {
    #         "status": match.like("Cancelled"),
    #         "onlineLpaId": match.regex("A17843895384", regex=r"^A\d{11}$"),
    #         "receiptDate": match.regex("2020-08-10", regex=r"^\d{4}-\d{2}-\d{2}$"),
    #         "statusDate": match.regex("2020-08-13", regex=r"^\d{4}-\d{2}-\d{2}$"),
    #         "cancellationDate": match.regex(
    #             "2020-08-16", regex=r"^\d{4}-\d{1,2}-\d{1,2}$"
    #         ),
    #         "dispatchDate": match.none(),
    #         "invalidDate": match.none(),
    #         "registrationDate": match.none(),
    #         "rejectedDate": match.none(),
    #         "withdrawnDate": match.none(),
    #     },
    #     min=1,
    # )

    expected = match.like('[{"status": "Cancelled"}]')

    (
        pact.upon_receiving("A request for LPA statuses")
        .given("A cancelled LPA with Online LPA ID A17843895384 exists")
        .with_request("POST", "/api/public/v1/lpas/statuses")
        .with_body({"lpa-online-tool-ids": ["A17843895384"]})
        .will_respond_with(200)
        .with_body(expected)
    )

    with pact.serve() as srv:
        app.sirius.sirius_base_url = srv.url

        response = app.test_client().post(
            f"/v1/lpa-online-tool/lpa-statuses",
            method="POST",
            content_type="application/json",
            data='{"lpa-online-tool-ids":["A17843895384"]}',
            environ_base=mock_environ
        )

        assert response.status_code == 200
