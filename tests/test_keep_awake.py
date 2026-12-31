import os

import pytest

from schemacraft_assistant.app import diagnostics as d


@pytest.mark.skipif(os.name != "nt", reason="Windows power API")
@pytest.mark.parametrize("code", [0, 20, 21])
def test_single_request_for_nested_tasks(monkeypatch, code):
    calls = []
    monkeypatch.setattr(d, "_execution_state", lambda flags: calls.append(flags) or 0x80000001)
    assert d.run("flow-boot", lambda: d.run("flow-pack", lambda: code, print), print) == code
    assert calls == [0x80000003, 0x80000001]


@pytest.mark.skipif(os.name != "nt", reason="Windows power API")
def test_restore_after_error(monkeypatch):
    calls = []
    monkeypatch.setattr(d, "_execution_state", lambda flags: calls.append(flags) or 0x80000000)
    with pytest.raises(ValueError), d.keep_awake(print):
        raise ValueError
    assert calls == [0x80000003, 0x80000000]


def test_request_failure_does_not_block(monkeypatch):
    monkeypatch.setattr(d, "_execution_state", lambda flags: 0)
    assert d.run("flow-boot", lambda: 0, print) == 0
