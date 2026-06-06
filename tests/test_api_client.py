import json

import requests

from nfe.api_client import _normalize_response


def test_normalize_response_with_json_payload():
    response = requests.Response()
    response.status_code = 200
    response._content = json.dumps({"ok": True}).encode("utf-8")
    response.headers["content-type"] = "application/json"

    normalized = _normalize_response(response)
    assert normalized["ok"] is True
    assert normalized["payload"] == {"ok": True}
