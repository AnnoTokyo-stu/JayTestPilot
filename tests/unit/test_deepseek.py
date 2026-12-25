import pytest

from app.api import model_execution as execution


@pytest.mark.parametrize("host", ["api.deepseek.com", "gateway.invalid"])
def test_provider_mapping(monkeypatch, host):
    def respond(method, url, headers, json):
        assert method == "POST"
        assert url == f"https://{host}/chat/completions"
        if host == "api.deepseek.com":
            assert json["thinking"] == {"type": "disabled"}
            assert json["max_tokens"] == 256 and "max_completion_tokens" not in json
        else:
            assert json["max_completion_tokens"] == 256 and "thinking" not in json
        return {
            "choices": [{"message": {"content": "OK"}}],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 2,
                "total_tokens": 12,
                "prompt_cache_hit_tokens": 4,
                "prompt_cache_miss_tokens": 6,
            },
        }

    monkeypatch.setattr(execution, "json_request", respond)
    target = execution.Target(kind="gateway", base_url=f"https://{host}", model="test")
    assert execution.execute_target(target, "synthetic") == (
        "OK",
        10,
        4 if host == "api.deepseek.com" else 0,
        2,
        None,
    )
