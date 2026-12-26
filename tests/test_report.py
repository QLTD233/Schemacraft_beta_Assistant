from __future__ import annotations

from schemacraft_assistant.flow.report import compact_texts, is_report


def test_report_needs_both_texts() -> None:
    assert is_report({"sign_ocr_1": "战 斗 报 告", "sign_ocr_2": "确 认"})
    assert not is_report({"sign_ocr_1": "战 斗 报 告", "sign_ocr_2": ""})
    assert not is_report({"sign_ocr_1": "普 通 遭 遇 战", "sign_ocr_2": "确 认"})


def test_compact_texts_strips_spaces() -> None:
    assert compact_texts({"a": "确 认 "}) == {"a": "确认"}
