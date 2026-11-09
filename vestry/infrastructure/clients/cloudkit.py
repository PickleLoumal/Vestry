"""Sequential, per-user CloudKit Web Services trial client (private database only).

Not a ledger sync engine. Keep one instance per authorization session. Apple may
rotate ckWebAuthToken on each response; never share this client between users.
"""

import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class CloudKitError(RuntimeError):
    """Sanitized provider error; never includes a credential-bearing request URL."""

    def __init__(self, code: str):
        self.code = code if re.fullmatch(r"[A-Z_0-9]+", code) else "PROVIDER_ERROR"
        super().__init__(f"CloudKit: {self.code}")


class CloudKitPrivateClient:
    def __init__(self, container: str, api_token: str, web_auth_token: str):
        if not re.fullmatch(r"iCloud\.[A-Za-z0-9.-]+", container):
            raise ValueError("A registered iCloud container ID is required")
        if not api_token or not web_auth_token:
            raise ValueError(
                "CloudKit API token and user web authentication token required"
            )
        self._base = (
            f"https://api.apple-cloudkit.com/database/1/{container}/development/private"
        )
        self._api_token = api_token
        self._web_auth_token = web_auth_token

    def _request(self, operation: str, body: dict | None = None) -> dict:
        query = urlencode(
            {"ckAPIToken": self._api_token, "ckWebAuthToken": self._web_auth_token}
        )
        request = Request(
            f"{self._base}/{operation}?{query}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        status = 200
        # urllib avoids the default httpx INFO request log, which includes tokens
        # in CloudKit's required query parameters. Never print raw exceptions.
        try:
            with urlopen(request, timeout=30) as response:
                raw = response.read()
        except HTTPError as exc:
            status = exc.code
            raw = exc.read()
        except (URLError, TimeoutError, OSError):
            raise CloudKitError("TRANSPORT_ERROR") from None
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise CloudKitError("INVALID_RESPONSE") from None
        if not isinstance(result, dict):
            raise CloudKitError("INVALID_RESPONSE")
        token = result.get("ckWebAuthToken")
        if isinstance(token, str) and token:
            self._web_auth_token = token
        if result.get("serverErrorCode"):
            raise CloudKitError(str(result["serverErrorCode"]))
        if status >= 400:
            raise CloudKitError(f"HTTP_{status}")
        return result

    def account_available(self) -> bool:
        return bool(self._request("users/current").get("userRecordName"))

    def _record(self, operation: str, body: dict, name: str) -> dict:
        records = self._request(operation, body).get("records")
        if (
            not isinstance(records, list)
            or len(records) != 1
            or not isinstance(records[0], dict)
        ):
            raise CloudKitError("INVALID_RESPONSE")
        record = records[0]
        if record.get("serverErrorCode"):
            raise CloudKitError(str(record["serverErrorCode"]))
        if record.get("recordName") != name:
            raise CloudKitError("INVALID_RESPONSE")
        return record

    def create_probe(self, name: str, payload: str) -> dict:
        return self._record(
            "records/modify",
            {
                "operations": [
                    {
                        "operationType": "create",
                        "record": {
                            "recordName": name,
                            "recordType": "VestryConnectivityProbe",
                            "fields": {"payload": {"value": payload}},
                        },
                    }
                ]
            },
            name,
        )

    def fetch_probe(self, name: str) -> dict:
        return self._record("records/lookup", {"records": [{"recordName": name}]}, name)

    def delete_probe(self, name: str, change_tag: str) -> dict:
        if not change_tag:
            raise ValueError("A record change tag is required for deletion")
        return self._record(
            "records/modify",
            {
                "operations": [
                    {
                        "operationType": "delete",
                        "record": {"recordName": name, "recordChangeTag": change_tag},
                    }
                ]
            },
            name,
        )
