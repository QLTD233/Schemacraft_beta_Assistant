"""CLI smoke tests: every subcommand runs offline and exits with the right code."""

from __future__ import annotations

import json
from pathlib import Path

from schemacraft_assistant.cli import main
from schemacraft_assistant.model.enums import NodeType
from schemacraft_assistant.model.graph import Graph, Node
from schemacraft_assistant.model.plane import Plane


def test_map_command(capsys) -> None:
    assert main(["map", "--seed", "3", "--plane", "1"]) == 0
    out = capsys.readouterr().out
    assert "第1图式" in out


def test_export_then_validate(tmp_path: Path, capsys) -> None:
    path = tmp_path / "run.json"
    assert main(["export", "--seed", "42", "--planes", "5", "--out", str(path)]) == 0
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert len(payload["planes"]) == 5
    assert main(["validate", "--file", str(path)]) == 0
    out = capsys.readouterr().out
    assert "0 个不合法" in out


def test_validate_reports_broken_plane(tmp_path: Path, capsys) -> None:
    broken = Plane(
        index=1,
        graph=Graph(
            [
                Node(0, 0, 1, NodeType.START),
                Node(1, 0, 0, NodeType.REST),
                Node(2, 1, 0, NodeType.BOSS),
            ],
            [(0, 1), (1, 2)],
        ),
        start=0,
        boss=2,
        rest=1,
    )
    path = tmp_path / "broken.json"
    path.write_text(json.dumps({"planes": [broken.to_dict()]}), encoding="utf-8")
    assert main(["validate", "--file", str(path)]) == 1
    assert "INVALID" in capsys.readouterr().out


def test_simulate_command(capsys) -> None:
    assert main(["simulate", "--seed", "42", "--planes", "3", "--replay"]) == 0
    out = capsys.readouterr().out
    assert "通位面" in out
    assert "HUD:" in out  # replay rendered


def test_simulate_writes_json(tmp_path: Path) -> None:
    path = tmp_path / "outcome.json"
    assert main(["simulate", "--seed", "1", "--planes", "1", "--json", str(path)]) == 0
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["policy"] == "safe"
    assert payload["detail"][0]["cleared"] is True


def test_bench_command(capsys) -> None:
    assert main(["bench", "--planes", "4", "--policies", "safe,greedy"]) == 0
    out = capsys.readouterr().out
    assert "safe" in out
    assert "greedy" in out


def test_demo_command(capsys) -> None:
    assert main(["demo", "--seed", "6", "--rolls", "1,2,3,1,1"]) == 0
    out = capsys.readouterr().out
    assert "全图" in out
    assert "第一帧" in out
