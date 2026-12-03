import httpx
import pytest

from app import cli
from app.config import Settings


def test_cli_loads_dotenv_and_runs_query(monkeypatch, tmp_path, capsys, caplog):
    caplog.set_level("INFO", logger=cli.__name__)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "LLM_MODEL=dotenv-model\n"
        "LLM_BASE_URL=https://test.invalid/v1\n"
        "LLM_API_KEY=test-key\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("LLM_MODEL", "process-model")
    for variable in ("LLM_BASE_URL", "LLM_API_KEY"):
        monkeypatch.setenv(variable, "")
        monkeypatch.delenv(variable)
    monkeypatch.setattr("sys.argv", ["history-agent", "查询记录"])

    async def respond(request):
        assert request.url.host == "test.invalid"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert b"process-model" in request.content
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop",
            "message": {"role": "assistant", "content": "回答"},
        }]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(cli.httpx, "AsyncClient", lambda: client)
    assert cli.main() == 0
    output = capsys.readouterr()
    assert output.out.strip() == "回答"
    assert "结束 · 查询完成 [completed, steps=1]" in output.err
    assert "数据源 · 经期/运动为本地模拟数据；文章读取 MySQL collect" in caplog.text


def test_invalid_model_url_is_a_configuration_error(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LLM_BASE_URL", "https://test.invalid:invalid/v1")
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        Settings.from_env()
