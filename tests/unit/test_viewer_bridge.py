import sys
from io import BytesIO

import pytest
from pypdf import PdfWriter
from scripts import mcp_viewer

from app.prd import _pdf_lines


def test_bridge_no_token(monkeypatch):
    monkeypatch.delenv("JTP_VIEWER_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["bridge"])
    with pytest.raises(SystemExit):
        mcp_viewer.main()


def test_bridge_no_token_in_command(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["bridge"])
    monkeypatch.setenv("JTP_VIEWER_TOKEN", "sentinel")
    monkeypatch.setattr(mcp_viewer.subprocess, "check_output", lambda *a, **k: "api01")

    def check(cmd, env):
        assert "sentinel" not in " ".join(cmd)
        assert env["JayTestPilot_MCP_TOKEN"] == "sentinel"
        assert "JTP_VIEWER_TOKEN" not in env
        return 0

    monkeypatch.setattr(mcp_viewer.subprocess, "call", check)
    assert mcp_viewer.main() == 0


def test_pdf_reader_empty_page():
    stream = BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(stream)
    assert list(_pdf_lines(stream.getvalue())) == []
