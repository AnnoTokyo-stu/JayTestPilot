"""Bounded JSON transport for deployment-configured service endpoints."""

import json
from time import monotonic
from urllib.parse import urlsplit

import requests


class UpstreamError(RuntimeError):
    reason = "UPSTREAM_ERROR"


class UpstreamTimeout(UpstreamError):
    reason = "TIMEOUT"


class InvalidUpstreamJSON(UpstreamError):
    reason = "INVALID_JSON"


def endpoint(url: str):
    if not isinstance(url, str):
        raise ValueError("Expected a configured URL")
    parts = urlsplit(url)
    if (not parts.hostname or parts.username or parts.password or parts.fragment
        or parts.query or (parts.scheme != "https" and not (
            parts.scheme == "http" and parts.hostname in {"127.0.0.1", "::1", "localhost"}
        ))):
        raise ValueError("Expected an HTTPS URL or an HTTP loopback URL")
    return parts


def json_request(method: str, url: str, **kwargs) -> dict:
    endpoint(url)
    try:
        with requests.Session() as client:
            client.trust_env = False
            with client.request(
                method, url, timeout=(3, 12), allow_redirects=False, stream=True, **kwargs,
            ) as response:
                if not 200 <= response.status_code < 300:
                    raise UpstreamError(f"Upstream HTTP {response.status_code}")
                start = monotonic()
                payload = bytearray()
                for chunk in response.iter_content(8192):
                    payload.extend(chunk)
                    if monotonic() - start > 15:
                        raise UpstreamTimeout("Upstream exceeded response deadline")
                    if len(payload) > 1_048_576:
                        raise UpstreamError("Upstream exceeded response limits")
        result = json.loads(payload)
        if not isinstance(result, dict):
            raise UpstreamError("Invalid upstream response")
        return result
    except requests.Timeout:
        raise UpstreamTimeout("Upstream timed out") from None
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise InvalidUpstreamJSON("Invalid upstream JSON") from None
    except (ValueError, requests.RequestException):
        raise UpstreamError("Invalid or unavailable upstream response") from None
