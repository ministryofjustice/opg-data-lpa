from flask import current_app
from werkzeug.exceptions import abort

from .helpers import custom_logger, get_event_details_for_logs
import json
import re
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait

from .sirius_helpers import (
    format_uid_response,
    format_online_tool_response,
    generate_sirius_url,
)

logger = custom_logger("handlers")

STATUSES_DEADLINE_SECONDS = 8
MAX_STATUS_IDS = 50
ONLINE_TOOL_ID_PATTERN = re.compile(r"^A\d{11}$")


def get_by_online_tool_id(lpa_online_tool_id):
    sirius_url = generate_sirius_url(lpa_online_tool_id=lpa_online_tool_id)

    try:
        (
            sirius_status_code,
            sirius_response,
        ) = current_app.sirius.send_request_to_sirius(
            key=lpa_online_tool_id, url=sirius_url, method="GET"
        )
        use_cache = current_app.sirius.use_cache
    except Exception as e:
        stack_trace = traceback.format_exc()
        message = f"Internal server error: {e} --- {stack_trace}"
        logger.error(
            message,
            extra=get_event_details_for_logs(
                status=500, key=lpa_online_tool_id, cache_used=False
            ),
        )
        abort(500)

    if sirius_status_code in [200, 410]:
        if len(sirius_response) > 0:
            try:
                response = (
                    format_online_tool_response(sirius_response=sirius_response)
                    if sirius_status_code == 200
                    else ""
                )
                logger.info(
                    "Get By Online Tool Id - OK",
                    extra=get_event_details_for_logs(
                        status=sirius_status_code,
                        key=lpa_online_tool_id,
                        cache_used=use_cache,
                    ),
                )
                return response, sirius_status_code
            except Exception as e:
                logger.error(
                    f"Error formatting sirius response: {e}",
                    extra=get_event_details_for_logs(
                        status=sirius_status_code,
                        key=lpa_online_tool_id,
                        cache_used=use_cache,
                    ),
                )
                abort(404)
        else:
            logger.error(
                f"Sirius data empty",
                extra=get_event_details_for_logs(
                    status=sirius_status_code,
                    key=lpa_online_tool_id,
                    cache_used=use_cache,
                ),
            )
            abort(404)
    else:
        logger.error(
            f"Sirius error: {sirius_status_code}",
            extra=get_event_details_for_logs(
                status=sirius_status_code, key=lpa_online_tool_id, cache_used=use_cache
            ),
        )
        abort(404)


def get_statuses_by_online_tool_ids(body):
    started = time.monotonic()
    lpa_online_tool_ids = _validate_online_tool_ids(body)

    sirius = current_app.sirius
    sirius_available = sirius.check_sirius_available()
    cache_used = not sirius_available and sirius.request_caching == "enabled"

    executor = ThreadPoolExecutor(max_workers=len(lpa_online_tool_ids))
    if sirius_available:
        futures = {
            executor.submit(
                _status_from_sirius,
                sirius,
                lpa_online_tool_id,
                generate_sirius_url(lpa_online_tool_id=lpa_online_tool_id),
            ): lpa_online_tool_id
            for lpa_online_tool_id in lpa_online_tool_ids
        }
    else:
        futures = {
            executor.submit(
                _status_from_cache, sirius, lpa_online_tool_id
            ): lpa_online_tool_id
            for lpa_online_tool_id in lpa_online_tool_ids
        }

    remaining_seconds = STATUSES_DEADLINE_SECONDS - (time.monotonic() - started)
    _, timed_out = wait(futures, timeout=max(remaining_seconds, 0))
    executor.shutdown(wait=False, cancel_futures=True)

    response = {}
    for future, lpa_online_tool_id in futures.items():
        if future in timed_out:
            failure = "Lookup did not finish before the deadline"
        elif future.exception() is not None:
            failure = f"Lookup failed: {future.exception()}"
        else:
            response[lpa_online_tool_id] = future.result()
            continue

        logger.warning(
            failure,
            extra=get_event_details_for_logs(
                status=503, key=lpa_online_tool_id, cache_used=cache_used
            ),
        )
        response[lpa_online_tool_id] = {"code": 503}

    code_counts = Counter(entry["code"] for entry in response.values())
    duration_ms = round((time.monotonic() - started) * 1000)
    logger.info(
        f"Get Statuses By Online Tool Ids - OK, ids: {len(response)}, "
        f"codes: {json.dumps(dict(sorted(code_counts.items())))}, "
        f"duration_ms: {duration_ms}",
        extra=get_event_details_for_logs(status=200, key=None, cache_used=cache_used),
    )

    return response


def _validate_online_tool_ids(body):
    lpa_online_tool_ids = body.get("ids") if isinstance(body, dict) else None

    if not isinstance(lpa_online_tool_ids, list):
        abort(400)
    if not 1 <= len(lpa_online_tool_ids) <= MAX_STATUS_IDS:
        abort(400)
    if not all(
        isinstance(lpa_id, str) and ONLINE_TOOL_ID_PATTERN.match(lpa_id)
        for lpa_id in lpa_online_tool_ids
    ):
        abort(400)

    return list(dict.fromkeys(lpa_online_tool_ids))


def _status_from_sirius(sirius, lpa_online_tool_id, url):
    sirius_status_code, sirius_response = sirius._get_data_from_sirius(url, "GET")

    if sirius_status_code not in [200, 404, 410]:
        logger.warning(
            f"Sirius error: {sirius_status_code}",
            extra={
                "key": lpa_online_tool_id,
                "status": sirius_status_code,
                "cache_used": False,
            },
        )

    if sirius.request_caching == "enabled" and sirius_status_code in [200, 410]:
        sirius._put_sirius_data_in_cache(
            key=lpa_online_tool_id, data=sirius_response, status=sirius_status_code
        )

    return _status_entry(sirius_status_code, sirius_response)


def _status_from_cache(sirius, lpa_online_tool_id):
    if sirius.request_caching != "enabled":
        return {"code": 503}

    sirius_status_code, sirius_response = sirius._get_sirius_data_from_cache(
        key=lpa_online_tool_id
    )

    return _status_entry(sirius_status_code, sirius_response)


def _status_entry(sirius_status_code, sirius_response):
    if sirius_status_code == 200 and sirius_response:
        return {
            "code": 200,
            "lpa": format_online_tool_response(sirius_response=sirius_response),
        }
    if sirius_status_code in [200, 404]:
        return {"code": 404}
    if sirius_status_code == 410:
        return {"code": 410}

    return {"code": 503}


def get_by_sirius_uid(sirius_uid):
    sirius_url = generate_sirius_url(sirius_uid=sirius_uid)

    try:
        (
            sirius_status_code,
            sirius_response,
        ) = current_app.sirius.send_request_to_sirius(
            key=sirius_uid, url=sirius_url, method="GET"
        )
        use_cache = current_app.sirius.use_cache
    except Exception as e:
        stack_trace = traceback.format_exc()
        logger.error(
            f"Internal server error: {e} --- {stack_trace}",
            extra=get_event_details_for_logs(
                status=500, key=sirius_uid, cache_used=False
            ),
        )
        abort(500)
    if sirius_status_code in [200, 410]:
        if len(sirius_response) > 0:
            try:
                response = (
                    format_uid_response(sirius_response=sirius_response)
                    if sirius_status_code == 200
                    else sirius_response[0]
                )

                logger.info(
                    "Get By Sirius UID - OK",
                    extra=get_event_details_for_logs(
                        status=sirius_status_code, key=sirius_uid, cache_used=use_cache
                    ),
                )

                return response, sirius_status_code
            except Exception as e:
                logger.error(
                    f"Error formatting sirius response: {e}",
                    extra=get_event_details_for_logs(
                        status=sirius_status_code, key=sirius_uid, cache_used=use_cache
                    ),
                )
                abort(404)
        else:
            logger.error(
                f"Sirius data empty",
                extra=get_event_details_for_logs(
                    status=sirius_status_code, key=sirius_uid, cache_used=use_cache
                ),
            )
            abort(404)
    else:
        logger.error(
            f"Sirius error: {sirius_status_code}",
            extra=get_event_details_for_logs(
                status=sirius_status_code, key=sirius_uid, cache_used=use_cache
            ),
        )
        abort(404)


def request_code(body):
    sirius_url = current_app.sirius.build_sirius_url(
        endpoint="api/public/v1/lpas/requestCode"
    )
    try:
        sirius_status_code, sirius_response = current_app.sirius.send_request_to_sirius(
            key=None,
            url=sirius_url,
            method="POST",
            data=json.dumps(body) if isinstance(body, dict) else body,
        )
    except Exception as e:
        stack_trace = traceback.format_exc()
        logger.error(
            f"Internal server error contacting Sirius: {e} --- {stack_trace}",
            extra=get_event_details_for_logs(
                status=500, key=str(body), cache_used=False
            ),
        )
        abort(500)
    if sirius_status_code != 204 and sirius_status_code != 200:
        logger.error(
            f"Sirius error: {sirius_status_code}",
            extra=get_event_details_for_logs(
                status=sirius_status_code, key=str(body), cache_used=False
            ),
        )
    else:
        logger.info(
            "Post Request Code - OK",
            extra=get_event_details_for_logs(
                status=sirius_status_code, key=str(body), cache_used=False
            ),
        )
    return sirius_response, sirius_status_code


def get_service_status():
    sirius_status = (
        "OK" if current_app.sirius.check_sirius_available() is True else "Unavailable"
    )

    if current_app.sirius.request_caching == "enabled":
        cache_status = (
            "OK" if current_app.sirius.check_cache_available() else "Unavailable"
        )
    else:
        cache_status = "Not enabled"

    return {
        "data": {
            "api-status": "OK",
            "sirius-status": sirius_status,
            "cache-status": cache_status,
        },
        "meta": None,
    }
