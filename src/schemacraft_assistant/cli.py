"""``schemacraft`` command line: simulate, benchmark, replay, validate, export.

All commands are offline — they never touch the game. Use them to:

* check the planner reaches the boss within five throws on a fresh random plane
  (``schemacraft simulate``),
* compare policies over hundreds of planes (``schemacraft bench``),
* eyeball the masked information state the script will later see
  (``schemacraft demo --artifacts artifacts``),
* validate a hand-annotated map extracted from screenshots
  (``schemacraft validate --file samples/run_seed42.json``).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import random
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from . import __version__
from .app import diagnostics, paths
from .capture.recovery import active_time, monitoring
from .config import DEFAULT_RULES, Rules
from .exporter import PayloadError, dump_json, load_payload, planes_from_payload, planes_to_payload
from .flow.labels import ui_matches
from .generator import GenerationError, GeneratorConfig, PlaneGenerator
from .model.plane import Plane
from .perception import MapScanError
from .policies import POLICY_NAMES, make_policy
from .render import (
    render_plane,
    render_replay,
    render_route_table,
    render_run_table,
    render_screen,
)
from .run import journal
from .run.cli import cmd_run
from .run.state import default_dir
from .simulator import FogMode, Simulator
from .waiting import polls, wait_frame


def _frame_rgb(frame: Any) -> Any:
    """把 Frame 转成 (h, w, 3) 的 numpy RGB 数组。"""

    import numpy as np

    frame = cast(Any, frame)

    pixels = getattr(frame, "pixels", None) or b""
    height = frame.height
    width = frame.width
    return np.frombuffer(pixels, np.uint8).reshape(height, width, 3)


def _emit(text: str) -> None:
    """UTF-8 output even on the GBK Windows console (garbled but never crashing)."""
    stream = cast(Any, sys.stdout)
    with contextlib.suppress(AttributeError, ValueError):  # pragma: no cover - exotic streams
        stream.reconfigure(encoding="utf-8", errors="replace")
    diagnostics.record(text)
    print(text, flush=True)


def _parse_rolls(text: str | None) -> tuple[int, ...] | None:
    if not text:
        return None
    values = tuple(int(chunk) for chunk in text.replace(",", " ").split())
    return values or None


def _add_rule_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--throws", type=int, default=5, help="每个位面的免费投掷次数（默认 5）")
    parser.add_argument("--min-roll", type=int, default=1, help="骰子最小点数（默认 1）")
    parser.add_argument("--max-roll", type=int, default=3, help="骰子最大点数（默认 3）")
    parser.add_argument("--event-extra", type=float, default=0.0, help="事件格给额外投掷的概率")
    parser.add_argument("--special-extra", type=float, default=0.0, help="特殊格给额外投掷的概率")


def _rules(args: argparse.Namespace) -> Rules:
    if args.throws == DEFAULT_RULES.throws_per_plane and args.min_roll == DEFAULT_RULES.min_roll \
            and args.max_roll == DEFAULT_RULES.max_roll:
        return DEFAULT_RULES
    return Rules(
        min_roll=args.min_roll,
        max_roll=args.max_roll,
        throws_per_plane=args.throws,
        event_extra_throw_prob=args.event_extra,
        special_extra_throw_prob=args.special_extra,
    )


def _plane(seed: int, index: int) -> Plane:
    return PlaneGenerator(seed=seed).generate(index)


# --------------------------------------------------------------------- commands
def cmd_map(args: argparse.Namespace) -> int:
    plane = _plane(args.seed, args.plane)
    known: set[int] | None = set() if args.mask else None
    _emit(
        render_plane(
            plane,
            current=plane.start,
            visited={plane.start},
            known=known,
            title=f"第{plane.index}图式 seed={args.seed} 首领距离={plane.distance_to_boss}"
            + ("（蒙版：类型不可见）" if args.mask else "（全知）"),
        )
    )
    if args.artifacts:
        from .render.mpl import save_plane_png

        out = save_plane_png(
            Path(args.artifacts) / f"plane_{args.seed}_{args.plane}.png",
            plane,
            current=plane.start,
            visited={plane.start},
            known=known,
        )
        _emit(f"已保存: {out}")
    return 0


def cmd_simulate(args: argparse.Namespace) -> int:
    rules = _rules(args)
    planes = PlaneGenerator(seed=args.seed).generate_run(args.planes)
    policy = make_policy(args.policy, seed=args.seed)
    simulator = Simulator(
        policy,
        rules,
        fog=args.fog,
        rng=random.Random(args.seed),
        roll_sequence=_parse_rolls(args.rolls),
    )
    outcomes = [simulator.run_plane(plane) for plane in planes]
    _emit(render_run_table(outcomes))
    cleared = sum(1 for outcome in outcomes if outcome.cleared)
    distortion = sum(outcome.distortion for outcome in outcomes)
    rolls = sum(outcome.rolls for outcome in outcomes)
    _emit("")
    _emit(
        f"总计: {cleared}/{len(outcomes)} 通位面 | 投掷 {rolls} | 图式扭曲 {distortion}"
        f" | 策略 {policy.name}"
    )
    if args.replay and outcomes:
        index = args.replay_plane - 1
        if not 0 <= index < len(outcomes):
            raise ValueError(f"--replay-plane 超出范围 1..{len(outcomes)}")
        _emit("")
        _emit(render_replay(planes[index], outcomes[index]))
    if args.verbose:
        for plane, outcome in zip(planes, outcomes, strict=True):
            _emit("")
            _emit(render_route_table(plane, outcome))
    if args.json:
        payload = {
            "seed": args.seed,
            "policy": policy.name,
            "fog": str(simulator.fog),
            "rules": {"throws": rules.throws_per_plane, "max_roll": rules.max_roll},
            "detail": [outcome.to_dict() for outcome in outcomes],
        }
        path = dump_json(args.json, payload)
        _emit(f"已写入: {path}")
    if args.artifacts and outcomes:
        from .render.mpl import save_replay_png

        out = save_replay_png(
            Path(args.artifacts) / f"replay_{args.seed}_{policy.name}.png",
            planes[0],
            outcomes[0],
        )
        _emit(f"已保存: {out}")
    return 0 if cleared == len(outcomes) else 1


def _bench_one(
    name: str,
    planes: Sequence[Plane],
    rules: Rules,
    fog: FogMode,
    seed: int,
) -> dict[str, float | int | str]:
    policy = make_policy(name, seed=seed)
    simulator = Simulator(policy, rules, fog=fog, rng=random.Random(seed))
    outcomes = [simulator.run_plane(plane) for plane in planes]
    count = len(outcomes)
    rolls = [outcome.rolls for outcome in outcomes]
    return {
        "policy": name,
        "planes": count,
        "cleared": sum(1 for outcome in outcomes if outcome.cleared),
        "success": sum(1 for outcome in outcomes if outcome.success),
        "avg_rolls": sum(rolls) / count,
        "max_rolls": max(rolls),
        "avg_distortion": sum(outcome.distortion for outcome in outcomes) / count,
        "avg_spare": sum(outcome.spare_throws for outcome in outcomes) / count,
    }


def cmd_bench(args: argparse.Namespace) -> int:
    rules = _rules(args)
    names = [chunk.strip() for chunk in args.policies.split(",") if chunk.strip()]
    unknown = [name for name in names if name not in POLICY_NAMES]
    if unknown:
        raise ValueError(f"未知策略 {unknown}，可选 {list(POLICY_NAMES)}")
    planes = [
        PlaneGenerator(seed=args.seed).generate(index) for index in range(1, args.planes + 1)
    ]
    rows = [_bench_one(name, planes, rules, FogMode(args.fog), args.seed) for name in names]

    header = (
        f"{'策略':<10}{'位面':>6}{'通关':>6}{'零扭曲通关':>10}"
        f"{'平均投掷':>10}{'最多投掷':>10}{'平均扭曲':>10}{'平均余量':>10}"
    )
    _emit(header)
    _emit("-" * len(header))
    for row in rows:
        _emit(
            f"{row['policy']:<10}{row['planes']:>6}{row['cleared']:>6}{row['success']:>10}"
            f"{row['avg_rolls']:>10.2f}{row['max_rolls']:>10}"
            f"{row['avg_distortion']:>10.2f}{row['avg_spare']:>10.2f}"
        )
    if args.artifacts:
        from .render.mpl import save_benchmark_png

        out = save_benchmark_png(
            Path(args.artifacts) / "benchmark.png",
            [
                (str(row["policy"]), int(row["success"]) / int(row["planes"]), float(row["avg_rolls"]))
                for row in rows
            ],
        )
        _emit(f"已保存: {out}")
    if args.json:
        path = dump_json(
            args.json,
            {"seed": args.seed, "planes": args.planes, "fog": args.fog, "results": rows},
        )
        _emit(f"已写入: {path}")
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    rules = _rules(args)
    plane = _plane(args.seed, args.plane)
    policy = make_policy(args.policy, seed=args.seed)
    simulator = Simulator(
        policy,
        rules,
        fog=args.fog,
        rng=random.Random(args.seed),
        roll_sequence=_parse_rolls(args.rolls),
    )
    _emit("=== 全图（玩家不可见，仅供对照）===")
    _emit(render_plane(plane, current=plane.start, visited={plane.start}))
    _emit("")
    _emit("=== 第一帧：未投掷，只看到起点周边骨架 ===")
    _emit(
        render_screen(
            plane,
            current=plane.start,
            visited={plane.start},
            roll=None,
            moves_left=rules.throws_per_plane,
            extra=0,
        )
    )
    outcome = simulator.run_plane(plane)
    _emit("")
    _emit("=== 每次投掷后的蒙版视野与决策 ===")
    _emit(render_replay(plane, outcome, show_legend=True))
    _emit("")
    _emit(render_route_table(plane, outcome))
    if args.artifacts:
        from .render.mpl import save_plane_png, save_replay_png

        base = Path(args.artifacts)
        opening_known = {plane.start, plane.boss}
        opening = save_plane_png(
            base / "demo_full.png",
            plane,
            current=plane.start,
            visited={plane.start},
            known=opening_known,
        )
        _emit(f"已保存: {opening}")
        _emit(f"已保存: {save_replay_png(base / 'demo_replay.png', plane, outcome)}")
    return 0 if outcome.cleared else 1


def cmd_validate(args: argparse.Namespace) -> int:
    planes = planes_from_payload(load_payload(args.file))
    bad = 0
    for plane in planes:
        problems = plane.validate()
        status = "OK" if not problems else "INVALID"
        _emit(
            f"第{plane.index}图式 [{status}] 节点={plane.node_count} "
            f"boss距离={plane.distance_to_boss} rest={plane.rest} boss={plane.boss}"
        )
        for problem in problems:
            _emit(f"  - {problem}")
        bad += bool(problems)
    _emit(f"共 {len(planes)} 个位面，{bad} 个不合法")
    return 0 if bad == 0 else 1


def cmd_export(args: argparse.Namespace) -> int:
    planes = PlaneGenerator(seed=args.seed).generate_run(args.planes)
    payload = planes_to_payload(
        planes,
        name=f"seed{args.seed}",
        seed=args.seed,
        rules=_rules(args),
        generator={"cols": GeneratorConfig().cols, "rows": GeneratorConfig().rows},
    )
    path = dump_json(args.out, payload)
    _emit(f"已导出 {len(planes)} 个位面 -> {path}")
    return 0


# ------------------------------------------------------------------ capture
def _window_title(args: argparse.Namespace) -> str | None:
    from .capture.windows import DEFAULT_TITLE

    return args.window if args.window is not None else DEFAULT_TITLE


def _window_class(args: argparse.Namespace) -> str | None:
    from .capture.windows import DEFAULT_CLASS

    return args.class_name if args.class_name is not None else DEFAULT_CLASS


def cmd_windows(args: argparse.Namespace) -> int:
    from .capture.windows import IS_WINDOWS, describe_windows, enable_dpi_awareness

    if not IS_WINDOWS:
        _emit("错误: 窗口捕获只支持 Windows")
        return 2
    enable_dpi_awareness()
    lines = describe_windows(min_client=args.min_client)
    if not lines:
        _emit("没有找到可见窗口")
        return 0
    _emit(f"可见窗口 {len(lines)} 个（按客户区面积降序）:")
    for line in lines:
        _emit("  " + line)
    return 0


def cmd_shot(args: argparse.Namespace) -> int:
    from .capture.windows import enable_dpi_awareness, grab_window

    enable_dpi_awareness()
    frame = grab_window(_window_title(args), _window_class(args), args.exe, backend=args.backend)
    if not frame.ok:
        _emit(f"截图失败: {frame.error}")
        return 2
    mismatch = frame.canonical_mismatch()
    if args.canonical and mismatch:
        frame = frame.to_canonical()
    out = args.out or Path("captures") / f"shot_{time.strftime('%Y%m%d_%H%M%S')}.png"
    path = frame.save(out)
    _emit(f"截图 {frame.width}x{frame.height} backend={frame.backend} -> {path}")
    if mismatch:
        _emit(f"注意: {mismatch}")
        if args.strict:
            return 2
    else:
        _emit("尺寸符合规范 2560x1440，坐标可直接用于模板。")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    from .capture.recorder import Recorder
    from .capture.windows import Window, enable_dpi_awareness

    enable_dpi_awareness()
    window = Window.find(
        _window_title(args), _window_class(args), args.exe, backend=args.backend
    )
    info = window.info
    _emit(
        f"窗口 {info.title!r} class={info.class_name} "
        f"client={info.client_width}x{info.client_height} dpi={info.dpi_scale:.2f}"
    )
    if info.client_size != (2560, 1440):
        _emit("提示: 画面不是 2560x1440；窗口化 2560x1440 才能得到规范坐标。")
    if args.duration is None and args.last is None:
        _emit("错误: 需要 --duration 或 --last（后者是“按停后保存最近 N 秒”）")
        return 2
    recorder = Recorder(window, fps=args.fps, region=args.region, quality=args.quality)
    result = recorder.record(
        args.out or Path("captures") / f"clip_{time.strftime('%Y%m%d_%H%M%S')}.mp4",
        duration=args.duration,
        last=args.last,
        progress=_emit,
    )
    _emit(result.summary())
    return 0


def cmd_launchers(args: argparse.Namespace) -> int:
    from .tools.launchers import write_launchers

    written = write_launchers(args.dir, python=args.python)
    _emit(f"已生成 {len(written)} 个文件 -> {Path(args.dir).resolve()}")
    for path in written:
        _emit("  " + path.name)
    _emit("先用 0-检查环境.cmd 自检，然后双击 1/2/3 号快捷方式。")
    return 0



def cmd_perceive(args: argparse.Namespace) -> int:
    from .capture import Window, pan_view
    from .capture.frame import image_from_file
    from .perception import DetectedMap, scan_frame, scan_frames, scan_path, stitch
    from .perception.hud import HudError, read_hud
    from .perception.mapstate import MapState
    from .render.pointmap import render_pointmap

    template = _load_grayscale(args.current_template) if args.current_template else None
    icons = None
    if args.icons:
        from .perception.icons import IconTemplates

        icons = IconTemplates(args.icons)

    views: list[DetectedMap] = []
    window = None
    burst = max(1, int(getattr(args, "burst", 1)))
    dark = bool(getattr(args, "dark", False))
    dark_templates = getattr(args, "dark_templates", None) or args.icons
    if args.image:
        views.extend(
            scan_path(
                str(path),
                current_template=template,
                icons=icons,
                dark=dark,
                dark_templates=dark_templates,
            )
            for path in args.image
        )
    else:
        window = Window.find(_window_title(args), _window_class(args), args.exe, backend=args.backend)
        frames = max(1, args.frames)
        for index in range(frames):
            if burst > 1:
                shots = []
                for shot_index in range(burst):
                    shots.append(window.grab())
                    if shot_index + 1 < burst:
                        time.sleep(max(0.0, float(args.interval)))
                views.append(
                    scan_frames(
                        shots,
                        current_template=template,
                        icons=icons,
                        dark=dark,
                        dark_templates=dark_templates,
                    )
                )
                _emit(f"连拍 {burst} 帧，按节点取最亮的一帧分类")
            else:
                views.append(
                    scan_frame(
                        window.grab(),
                        current_template=template,
                        icons=icons,
                        dark=dark,
                        dark_templates=dark_templates,
                    )
                )
            if index + 1 < frames and (args.pan_x or args.pan_y):
                count = pan_view(window, args.pan_x, args.pan_y)
                _emit(f"已平移视图（{count} 次拖动），等待画面稳定")
                time.sleep(0.5)

        if getattr(args, "auto_pan", False) and window is not None and views:
            from .perception.fit import clipped_nodes, needs_pan

            shift = needs_pan(views[-1])
            if shift:
                clipped = clipped_nodes(views[-1])
                _emit(f"检测到被遮挡节点 {clipped}，平移 {abs(shift):.0f}px 后重扫")
                pan_view(window, 0, shift)
                time.sleep(0.9)
                views = [
                    scan_frame(
                        window.grab(),
                        current_template=template,
                        icons=icons,
                        dark=dark,
                        dark_templates=dark_templates,
                    )
                ]

    detected = views[0] if len(views) == 1 else stitch(views)

    state_path = getattr(args, "state", None)
    if state_path:
        target = Path(state_path)
        fresh = getattr(args, "reset_state", False) or not target.exists()
        memory = MapState() if fresh else MapState.load(target)
        result = memory.merge(detected, note=args.title, connected_only=getattr(args, "connected_only", False))
        memory.plane = memory.plane if memory.plane is not None else getattr(args, "plane", None)
        memory.save(target)
        _emit(f"路线记忆：{result.describe()}；累计 {memory.size} 节点 / {len(memory.edges)} 连线")
        if memory.current is not None and memory.current in memory.nodes:
            node = memory.nodes[memory.current]
            _emit(f"当前位置：世界坐标 ({node.x:.0f}, {node.y:.0f})")
        detected = memory.to_detected(width=detected.width, height=detected.height)
    roll = args.roll
    moves_left = args.moves_left
    if args.hud:
        try:
            if args.image:
                probe = image_from_file(args.image[0])
            else:
                assert window is not None
                probe = window.grab()
            hud = read_hud(probe)
        except HudError:
            raise
        _emit(f"HUD：{hud.describe()}")
        if roll is None and hud.roll is not None:
            roll = hud.roll
        if moves_left is None and hud.throws is not None:
            moves_left = hud.throws
    if args.json:
        _emit(json.dumps(detected.to_dict(), ensure_ascii=False, indent=2))
    _emit(
        render_pointmap(
            detected,
            title=args.title,
            roll=roll,
            moves_left=moves_left,
            cjk=args.cjk,
            ascii_only=args.ascii,
        )
    )
    missing = 1 if not detected.nodes else 0
    if missing:
        _emit("提示：没有识别到节点。确认画面停在图式地图上、蓝色可达区域已出现。")
    return missing


def cmd_hud(args: argparse.Namespace) -> int:
    from .capture import Window
    from .capture.frame import image_from_file
    from .perception.hud import HudReader, read_hud

    if args.image:
        frame = image_from_file(args.image)
    else:
        window = Window.find(_window_title(args), _window_class(args), args.exe, backend=args.backend)
        frame = window.grab()
    reader = HudReader(args.templates) if args.templates else None
    hud = read_hud(frame, reader=reader)
    if args.json:
        _emit(json.dumps(hud.to_dict(), ensure_ascii=False))
    else:
        _emit(hud.describe())
    return 0 if (hud.roll_glyph is not None or hud.throws_glyph is not None) else 1


def cmd_reward(args: argparse.Namespace) -> int:
    import cv2
    import numpy as np

    from .capture import Window
    from .capture.frame import image_from_file
    from .data.identities import load_identities
    from .perception.reward import read_reward_screen
    from .tools import windows_ocr

    if args.image:
        frame = image_from_file(args.image)
    else:
        window = Window.find(_window_title(args), _window_class(args), args.exe, backend=args.backend)
        frame = window.grab()
    rgb = np.frombuffer(frame.pixels or b"", dtype=np.uint8).reshape(frame.height, frame.width, 3)
    try:
        screen = read_reward_screen(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    except windows_ocr.OcrUnavailable as exc:
        _emit(f"Windows OCR 不可用：{exc}")
        return 2

    table = None
    try:
        table = load_identities(args.lcwa) if args.lcwa else load_identities()
    except OSError as exc:  # pragma: no cover - depends on the machine
        _emit(f"（没读到 LCWA 人格表：{exc}，只输出 OCR 名字）")

    resolved: list[dict[str, Any]] = []
    for card in screen.cards:
        record, score = (None, 0.0)
        if table is not None and card.kind == "identity" and card.name:
            record, score = table.match(card.name)
        entry = card.to_dict()
        entry["identity_id"] = record.id if record is not None else None
        entry["rarity"] = record.rarity if record is not None else None
        entry["sinner"] = record.sinner if record is not None else None
        entry["match"] = round(score, 3)
        resolved.append(entry)

    if args.json:
        _emit(json.dumps({"cards": resolved}, ensure_ascii=False, indent=2))
        return 0

    _emit(f"奖励候选卡：{len(screen.identities)} 张人格 / {len(screen.egos)} 张 E.G.O.")
    for entry in resolved:
        kind = "人格" if entry["kind"] == "identity" else "E.G.O."
        shard = f"残片+{entry['shard']}" if entry.get("shard") is not None else "残片?"
        identity = entry.get("identity_id") or "-"
        rarity = f"R{entry['rarity']}" if entry.get("rarity") is not None else "R?"
        name = entry.get("name") or "?"
        status = f"  {entry['status']}" if entry.get("status") else ""
        _emit(f"[{entry['index']}] {kind:<6} {name:<14} {shard:<7} {identity} {rarity}{status}")
    return 0 if screen.cards else 1


def _load_grayscale(path: str) -> Any:
    import cv2

    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"cannot read template: {path}")
    return image


def cmd_roi(args: argparse.Namespace) -> int:
    from .tools.roi_gui import main as roi_main

    return roi_main(list(getattr(args, "roi_args", [])))


# ------------------------------------------------------------------------ parser
def cmd_roimatch(args: argparse.Namespace) -> int:
    import cv2
    import numpy as np

    from .capture.frame import image_from_file
    from .perception.roimatch import RoiMatchError, RoiTemplates

    frame = image_from_file(args.image)
    if frame.pixels is None:
        raise ValueError(f"无法读取图片：{args.image}")
    rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    try:
        templates = RoiTemplates.load(args.sidecar, templates=args.templates)
    except RoiMatchError as exc:
        _emit(f"错误: {exc}")
        return 1
    hits = templates.match(
        bgr,
        threshold=args.threshold,
        allow_unknown=args.allow_unknown,
        min_child_score=args.min_child_score,
    )
    payload = [hit.to_dict() for hit in hits]
    _emit(json.dumps({"count": len(hits), "hits": payload}, ensure_ascii=False))
    if args.json is not None:
        args.json.write_text(json.dumps({"count": len(hits), "hits": payload}, ensure_ascii=False, indent=2), "utf-8")
    return 0


def cmd_flow(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    if args.image is not None:
        from .capture.frame import image_from_file

        frame = image_from_file(args.image)
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"错误: {exc}")
            return 1
        frame = window.grab()
    try:
        match = book.match(frame, threshold=args.threshold, ocr=args.ocr)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    if match is None:
        _emit("未匹配到已登记的流程画面")
        if args.image is None:
            w = Window.find(title=args.window, class_name=args.class_name)
            out = Path(args.save) if args.save else None
            if out is not None:
                w.grab().save(out)
                _emit(f"已保存当前截图：{out}")
        return 1
    _emit(f"当前画面：{match.spec.key}（{round(match.score, 3)}）")
    if match.texts:
        for name, text in sorted(match.texts.items()):
            _emit(f"  {name}: {text}")
    if args.json is not None:
        args.json.write_text(json.dumps(match.to_dict(), ensure_ascii=False, indent=2) + "\n", "utf-8")
    return 0


def cmd_flow_run(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import run_step
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    return run_step(
        book,
        window,
        args.scenario,
        args.step,
        ocr=not args.no_ocr,
        log=log,
        dry_run=args.dry_run,
    )


def cmd_select_sim(args: argparse.Namespace) -> int:
    from .run.selection import (
        SelectionError,
        load_catalog,
        plan_team,
        session,
        write_session,
    )

    try:
        team = [part.strip() for part in str(args.team).split(",") if part.strip()]
        required = _split_sinner_arg(str(getattr(args, "required", "") or ""))
        priority = _split_sinner_arg(str(getattr(args, "priority", "") or ""))
        if required is None or priority is None:
            _emit("--required/--priority 要写成「罪人编号:人格名」，例如 03:高级定制::黑派 品牌经理")
            return 2
        catalog = load_catalog()
        plan = plan_team(
            catalog,
            team=team,
            required_sinner=required[0] or None,
            required_name=required[1] or None,
            priority_sinner=priority[0] or None,
            priority_name=priority[1] or None,
            budget=args.budget,
            capacity=args.capacity,
        )
    except (SelectionError, FileNotFoundError) as exc:
        _emit(f"错误: {exc}")
        return 2
    _emit(plan.describe())
    data = session(plan, scenario=args.scenario, plane=args.plane, run_id=args.run_id)
    if args.json:
        _emit(json.dumps(data, ensure_ascii=False, indent=2))
    path = args.out
    if path is None:
        path = default_dir() / f"selection_{data['run_id']}.json"
    write_session(data, path)
    _emit(f"session 已写入 {path}")
    return 0


def _split_sinner_arg(text: str) -> tuple[str, str] | None:
    """``"03:名字"`` → ``("03", "名字")``；空串 → ``("", "")``；格式错 → ``None``。"""

    if not text:
        return ("", "")
    if ":" not in text:
        return None
    sinner, _, name = text.partition(":")
    return (sinner.strip(), name.strip())


@journal.guarded
def cmd_select_run(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.ocr import OcrUnavailable
    from .flow.screens import FlowError, load_book
    from .flow.select import SelectError, Selector, match_name
    from .run.selection import (
        SelectionError,
        load_catalog,
        plan_team,
        session,
        sinner_names,
        write_session,
    )

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    try:
        team = [part.strip() for part in str(args.team).split(",") if part.strip()]
        required = _split_sinner_arg(str(getattr(args, "required", "") or ""))
        priority = _split_sinner_arg(str(getattr(args, "priority", "") or ""))
        if required is None or priority is None:
            _emit("--required/--priority 要写成「罪人编号:人格名」，例如 03:高级定制::黑派 品牌经理")
            return 2
        catalog = load_catalog()
        plan = plan_team(
            catalog,
            team=team,
            required_sinner=required[0] or None,
            required_name=required[1] or None,
            priority_sinner=priority[0] or None,
            priority_name=priority[1] or None,
            budget=args.budget,
            capacity=args.capacity,
        )
    except (SelectionError, FileNotFoundError) as exc:
        _emit(f"错误: {exc}")
        return 2
    log(plan.describe().replace("\n", "\n" + " " * 11))

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    selector = Selector(book, window, scenario=args.scenario, step=args.step, log=log)
    try:
        slots, budget = selector.read_slots()
    except SelectError as exc:
        _emit(f"错误: {exc}")
        return 1
    if slots is None and selector.button_lit():
        slots = args.capacity
        log("数字读不出来，但按钮已亮成蓝底 → 判定 4/4")
    log(f"当前：构筑开始 {slots}/4，剩余经费 {budget}")
    if args.dry_run:
        log("dry-run：不点击")
        return 0
    if slots is None or budget is None:
        _emit("错误：读不到「构筑开始」或「剩余经费」，先别动手")
        return 1
    names = sinner_names()
    for attempt in range(3):
        try:
            if slots or attempt:
                selector.clear_team()
                slots, budget = selector.read_slots()
                if (slots, budget) != (0, args.budget):
                    raise SelectError(f"清空后人数或经费异常：{slots}/4，经费 {budget}")
            selector.ensure_list()
            for index, pick in enumerate(plan.picks, start=1):
                card = pick.card
                want = names.get(card.sinner, card.sinner)
                read = selector.click_sinner(int(card.sinner))
                _matched, ratio = match_name(read, [want])
                log(f"  [{index}/4] 切到 {card.sinner} {want}，读到「{read}」（{ratio:.2f}）")
                if ratio < 0.5:
                    raise SelectError(f"罪人没切过去：期待 {want}，读到 {read}")
                candidates = [item.name for item in catalog.get(card.sinner, [])]
                found = selector.find_card(card.name, candidates)
                selector.pick_card(
                    found,
                    expect_slots=index,
                    expect_budget=pick.budget_after,
                    cost=card.cost,
                )
                log(f"  [{index}/4] 已选 {card.name}（cost {card.cost}）")
            break
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用：{exc}")
            return 1
        except SelectError as exc:
            if attempt == 2:
                _emit(f"初始选人失败：{exc}")
                return 1
            log(f"{exc}，重新核对并按原计划重选（{attempt+1}/2）")
            time.sleep(1)

    data = session(plan, scenario=args.scenario, plane=args.plane, run_id=args.run_id)
    data["priority_sinner"] = priority[0] or ""
    path = args.out or (default_dir() / f"selection_{data['run_id']}.json")
    write_session(data, path)
    log(f"完成：队伍 4/4，session 写入 {path}")
    if getattr(args, "enter", False):
        from .run.selection import save_initial_run

        log(f"本局编队已写入 {save_initial_run(data, pending=True)}")
        journal.sent()
        if not selector.enter():
            journal.finish(False, log)
            _emit("错误：没能点进「构筑开始」，已撤销预写")
            return 1
        journal.finish(True, log)
    return 0


def cmd_flow_boot(args: argparse.Namespace) -> int:
    """一条命令跑完：入口 → 通行证 → 进入 → 随机/手动编队 → 选人 → 构筑开始。"""

    from argparse import Namespace

    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import run_start, run_steps
    from .flow.screens import FlowError, load_book

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    from .flow.actions import WEEKLY_DONE
    from .flow.session import supervise

    if getattr(args, "lock_resolution", True):
        from .capture.resolution import parse_resolution, start_resolution_lock

        try:
            lock_w, lock_h = parse_resolution(getattr(args, "resolution", "2560x1440"))
        except ValueError as exc:
            _emit(f"错误: {exc}")
            return 1
        log(f"已开启画面尺寸自动锁定：{lock_w}×{lock_h}")
        start_resolution_lock(window, lock_w, lock_h, log=log)

    mode = getattr(args, "run_mode", None)

    def start_one() -> int:
        code = run_start(
            book,
            window,
            args.scenario,
            ocr=not args.no_ocr,
            log=log,
            dry_run=args.dry_run,
            max_weekly_xp=args.max_weekly_xp,
            weekly=mode == "weekly" if mode else args.max_weekly_xp is not None,
        )
        if args.dry_run or code == WEEKLY_DONE:
            return code
        if code != 0:
            _emit(f"启动流程返回 {code}，停止")
            return code
        code = run_steps(book, window, args.scenario, ["3_1", "3_2", "3_3"], ocr=not args.no_ocr, log=log)
        if code != 0:
            _emit(f"进入选人失败（{code}），停止")
            return code
        select_args = Namespace(
            root=args.root,
            scenario=args.scenario,
            step="4_1",
            team=args.team,
            required=args.required,
            priority=args.priority,
            budget=args.budget,
            capacity=args.capacity,
            window=args.window,
            class_name=args.class_name,
            plane=1,
            run_id=None,
            out=None,
            dry_run=args.dry_run,
            enter=True,
        )
        return cmd_select_run(select_args)

    if not mode or args.dry_run:
        code = start_one()
        return 0 if code == WEEKLY_DONE else code
    manual = {5} if mode == "single" and getattr(args, "manual_boss_5", False) else set()
    return supervise(
        window, start_one, mode, manual, log,
        lambda command: _node_action(args, command),
        route_mode=getattr(args, "route_mode", "recommended"),
    )


def _node_action(args: argparse.Namespace, command: list[str]) -> int:
    if command[0] != "flow-reward":
        args.selected_pack = None
    flags = [] if command[0] in {"flow-pack", "flow-form"} else ["--apply"]
    return main([*command, *flags, "--window", args.window,
                 "--class-name", args.class_name or "UnityWndClass"], node_context=args)


def _node_ready(args: argparse.Namespace) -> bool:
    from .flow.plane_record import recorded_plane
    from .run import journal

    if args.image is not None or args.enter_only:
        return True
    if journal.pending().exists():
        _emit("存在未核实的预写，请先恢复本局")
        return False
    plane = recorded_plane()
    if not (args.plane or plane) or (args.plane and plane and args.plane != plane):
        _emit("请提供与本局一致的 --plane 层数")
        return False
    return True


def _finish_node(args: argparse.Namespace, window: Any, kind: str = "") -> int:
    """由寻路或单步命令点击节点后调用，等到地图重新稳定或进入结算。"""
    from .app import paths
    from .app.config import runtime_config
    from .flow import plane_record, session

    cfg = runtime_config(paths.root())
    manual = {5} if cfg.run_mode == "single" and cfg.manual_boss_5 else set()
    plane = args.plane or plane_record.recorded_plane()
    if not plane:
        _emit("请指定 --plane 或先建立本局记录")
        return 1
    encounter = {"battle": "ordinary", "elite": "ordinary"}.get(kind, kind)
    progress = session.Progress(plane, encounter=encounter)
    return session.monitor(window, progress, cfg.run_mode, manual, _emit,
                           lambda command: _node_action(args, command), until_map=True)


def cmd_flow_plane5(args: argparse.Namespace) -> int:
    """第 5 图式：一次性质心差 → 首领格相对当前格偏移（记录 JSON）。"""
    import time

    import numpy as np

    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.mapscan2 import load_bgr
    from .flow.plane5 import measure_plane5, record_plane5_hint

    state_path = Path(args.state) if args.state else default_dir() / "plane5_hint.json"
    if args.image is not None:
        bgr = load_bgr(args.image)
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except (WindowNotFound, Exception) as exc:
            _emit(f"错误: 找不到游戏窗口（{exc}）")
            return 1
        if args.roll:
            from .capture.input import click

            click(window, 2140, 1120)
            time.sleep(1.8)
        fr = window.grab()
        if fr.pixels is None:
            _emit("错误: 截图没有像素数据")
            return 1
        frame = np.frombuffer(fr.pixels, np.uint8).reshape(fr.height, fr.width, 3)
        bgr = frame[:, :, ::-1].copy()
    offset, message = measure_plane5(bgr, step=args.step, views=[load_bgr(v) for v in args.view])
    if offset is None:
        _emit(f"未测量第5层首领位置：{message}")
        return 1
    _emit(offset.describe())
    from .run.updates import current

    run = current() if args.image is None else None
    if args.image is not None and not args.state:
        _emit("离线测量不覆盖本局记录，可用 --state 另存")
        return 0
    recorded, data = record_plane5_hint(state_path, offset, force=args.force or run is None,
                                        run_id=run.run_id if run else None)
    if recorded:
        _emit(f"已记录（仅第5层一次）→ {state_path}")
    else:
        _emit(f"已有第5层记录，跳过（旧: dcol={data.get('dcol')} drow={data.get('drow')}）→ {state_path}")
    return 0


def cmd_flow_mapscan(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.mapmodel import build_model, locate_current
    from .flow.mapscan2 import load_bgr, prepare_route_scan, scan_map

    if args.image is not None:
        bgr = load_bgr(args.image)
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except (WindowNotFound, Exception) as exc:
            _emit(f"错误: 找不到游戏窗口（{exc}）")
            return 1
        fr = window.grab()
        if fr.pixels is None:
            _emit("错误: 截图没有像素数据")
            return 1
        import numpy as np

        frame = np.frombuffer(fr.pixels, np.uint8).reshape(fr.height, fr.width, 3)
        bgr = frame[:, :, ::-1].copy()

    from .flow.mapread import read_map_state

    hud = read_map_state(bgr)
    _emit(hud.describe())
    scan = scan_map(bgr)
    if args.current is not None:
        current = args.current
    else:
        found = locate_current(bgr)
        current = None if found is None else (found[1], found[2])
    prepare_route_scan(bgr, scan, current)
    if not scan.nodes:
        _emit("没有可定位节点，等待地图展开")
        return 1
    target = None
    if current is not None and not scan.boss and (args.view or scan.hint):
        from .flow.plane5 import measure_plane5

        target, reason = measure_plane5(bgr, current=current, views=[load_bgr(v) for v in args.view])
        _emit(target.describe() if target else reason)
    model = build_model(scan, current=current)
    _emit(model.describe())
    reachable = model.reachable(args.roll) if args.roll is not None else []
    if args.roll is not None:
        _emit(f"骰子 {args.roll} → 当前节点 {model.current}，可达 {reachable}")
    _emit(scan.describe())
    for index, node in enumerate(scan.nodes):
        _emit(f"  [{index}] {node.kind:8s} ({node.x},{node.y}) size={node.size}")
    if args.json:
        data: dict[str, Any] = {
            "plane5_target": target.to_dict() if target else None,
            "step": int(scan.step or 0),
            "current": model.current,
            "hud": {"dice": hud.dice, "throws": hud.throws, "extra": hud.extra},
            "nodes": [
                {"i": int(i), "kind": n.kind, "x": int(n.x), "y": int(n.y), "size": int(n.size)}
                for i, n in enumerate(scan.nodes)
            ],
            "edges": [[int(a), int(b)] for a, b in scan.edges],
            "hint": None if scan.hint is None else {"x": scan.hint.x, "y": scan.hint.y},
            "boss": None if scan.boss is None else {"x": scan.boss.x, "y": scan.boss.y},
        }
        if args.roll is not None:
            data["roll"] = args.roll
            data["current"] = model.current
            data["reachable"] = reachable
        args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        _emit(f"已写入 {args.json}")
    if args.save:
        import cv2

        vis = bgr.copy()
        colors = {"blue": (0, 255, 0), "hint": (0, 0, 255), "boss": (255, 0, 255)}
        for node in scan.nodes:
            color = colors.get(node.kind, (0, 255, 255))
            cv2.circle(vis, (node.x, node.y), max(14, node.size // 2), color, 3)
        for a, b in scan.edges:
            cv2.line(vis, (scan.nodes[a].x, scan.nodes[a].y), (scan.nodes[b].x, scan.nodes[b].y), (255, 255, 0), 2)
        cv2.imencode(".png", vis)[1].tofile(str(args.save))
        _emit(f"标注图已写入 {args.save}")
    return 0


def cmd_flow_boss(args: argparse.Namespace) -> int:
    """无蓝格状态：环扫首领 → 点击 → 用「头目遭遇战」页确认。"""
    import time

    import numpy as np

    from .capture.frame import Frame
    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.mapmodel import find_current
    from .flow.mapscan2 import find_boss_around, scan_map
    from .flow.screens import load_book, read_texts
    from .tools.windows_ocr import OcrUnavailable

    if not _node_ready(args):
        return 1
    book = load_book(Path(args.root))
    spec = book.spec(args.screen)

    if args.image is not None:
        import cv2

        img = cv2.imdecode(np.fromfile(str(args.image), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _emit(f"错误: 读不到图片 {args.image}")
            return 1
        h, w = img.shape[:2]
        frame = Frame(width=w, height=h, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        window = None
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"错误: 找不到游戏窗口（{exc}）")
            return 1
        frame = window.grab()

    def encounter(frame: Any) -> str | None:
        try:
            texts = read_texts(spec, frame)
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用: {exc}")
            return None
        text = texts.get("sign_ocr_1", "")
        _emit(f"OCR sign_ocr_1 = {text!r}")
        compact = "".join(text.split())
        return text if "头目遭遇战" in compact else None

    if encounter(frame) is not None:
        _emit("已在「头目遭遇战」页（无蓝格首领判断成功）")
        return 0 if window is None or args.enter_only else _finish_node(args, window, "boss")
    if args.image is not None:
        _emit("该图片不是「头目遭遇战」页")
        return 1
    assert window is not None

    if frame.pixels is None:
        _emit("错误: 截图没有像素数据")
        return 1
    bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)[:, :, ::-1].copy()
    scan = scan_map(bgr)
    found = find_current(bgr)
    current = None if found is None else (int(found[0]), int(found[1]))
    _emit(scan.describe())
    _emit(f"当前位置: {current}")
    if current is None:
        _emit("错误: 找不到当前位置")
        return 1
    # 此命令直接点击首领，不能绕开前三层的全清策略。
    from .flow.mapscan2 import prepare_route_scan
    from .flow.plane_record import recorded_plane

    plane = args.plane or recorded_plane()
    if plane is None or plane <= 3:
        prepare_route_scan(bgr, scan, None)
        remaining = [n for n in scan.nodes if n.kind in {"battle", "elite", "blue"}]
        if remaining:
            _emit(f"仍有 {len(remaining)} 个战斗、精锐或未辨明蓝格，暂停直进首领，请先寻路")
            return 1
    existing = [(n.x, n.y) for n in scan.nodes]
    hit = find_boss_around(bgr, current, float(scan.step or 196), existing)
    if hit is None:
        _emit("错误: 环扫没有找到首领")
        return 1
    x, y, score = hit
    _emit(f"环扫命中首领 ({x},{y}) score={score:.3f}，点击")
    click(window, x, y)
    for _ in range(args.attempts):
        time.sleep(0.6)
        frame = window.grab()
        if encounter(frame) is not None:
            _emit("已进入「头目遭遇战」")
            if args.save:
                fr = window.grab()
                if fr.pixels is not None:
                    img = np.frombuffer(fr.pixels, np.uint8).reshape(fr.height, fr.width, 3)[:, :, ::-1]
                    import cv2

                    cv2.imencode(".png", img)[1].tofile(str(args.save))
                    _emit(f"截图已写入 {args.save}")
            return 0 if args.enter_only else _finish_node(args, window, "boss")
    _emit("超时: 没有进入「头目遭遇战」")
    return 1


def cmd_flow_enter(args: argparse.Namespace) -> int:
    """点地图节点 → OCR「进入表象」→ 点进入。"""
    import time

    import numpy as np

    from .capture.frame import Frame
    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.mapscan2 import scan_map
    from .flow.screens import load_book, read_texts
    from .tools.windows_ocr import OcrUnavailable

    if not _node_ready(args):
        return 1
    book = load_book(Path(args.root))
    spec = book.spec(args.screen)
    if args.image is not None:
        import cv2

        img = cv2.imdecode(np.fromfile(str(args.image), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _emit(f"错误: 读不到图片 {args.image}")
            return 1
        h, w = img.shape[:2]
        frame = Frame(width=w, height=h, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        window = None
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"错误: 找不到游戏窗口（{exc}）")
            return 1
        frame = window.grab()

    def button_text(frame: Any) -> str | None:
        try:
            texts = read_texts(spec, frame)
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用: {exc}")
            return None
        text = texts.get("ocr_2", "")
        compact = "".join(text.split())
        _emit(f"OCR ocr_2 = {text!r}")
        return compact if ui_matches("进入表象", compact) else None

    def button_center(frame: Any) -> tuple[int, int]:
        scale = frame.width / max(1, spec.width)
        box = spec.text_boxes().get("ocr_2")
        if box is None:
            return (0, 0)
        bx, by, bw, bh = box
        return (round((bx + bw / 2) * scale), round((by + bh / 2) * scale))

    if args.image is not None:
        return 0 if button_text(frame) is not None else 1

    assert window is not None
    if button_text(frame) is not None:
        x, y = button_center(frame)
        _emit(f"已在进入界面，直接点击「进入表象」 ({x},{y})")
    else:
        if frame.pixels is None:
            _emit("错误: 截图没有像素数据")
            return 1
        bgr = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)[:, :, ::-1].copy()
        if args.node is not None:
            x, y = args.node
        else:
            scan = scan_map(bgr)
            _emit(scan.describe())
            blues = [n for n in scan.nodes if n.kind == "blue"]
            if not blues:
                _emit("错误: 没找到可点击的蓝色节点")
                return 1
            node = blues[0]
            x, y = node.x, node.y
        _emit(f"点击地图节点 ({x},{y})")
        click(window, x, y)
        if not args.enter_only:
            return _finish_node(args, window, args.kind)
        ok = False
        for _ in range(args.attempts):
            time.sleep(0.6)
            frame = window.grab()
            if button_text(frame) is not None:
                ok = True
                break
        if not ok:
            _emit("超时: 点击节点后没有出现「进入表象」")
            return 1
        x, y = button_center(frame)
        _emit(f"点击「进入表象」 ({x},{y})")
    if not args.enter_only:
        return _finish_node(args, window, args.kind)
    click(window, x, y)
    time.sleep(1.2)
    after = window.grab()
    left = button_text(after)
    if args.save:
        import cv2

        if after.pixels is not None:
            img = np.frombuffer(after.pixels, np.uint8).reshape(after.height, after.width, 3)[:, :, ::-1]
            cv2.imencode(".png", img)[1].tofile(str(args.save))
            _emit(f"截图已写入 {args.save}")
    if left is not None:
        _emit("警告: 点击后「进入表象」仍在，可能没进入")
        return 1
    _emit("已进入节点（进入表象页已关闭）")
    return 0


def cmd_flow_settlement(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    import cv2
    import numpy as np

    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow import settlement

    if args.image is not None:
        frame = cv2.imdecode(np.fromfile(args.image, np.uint8), cv2.IMREAD_COLOR)
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"找不到游戏窗口 {exc}")
            return 1

        def grab() -> Any:
            shot = window.grab()
            rgb = np.frombuffer(shot.pixels or b"", np.uint8).reshape(shot.height, shot.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        frame = grab()

    state = settlement.read(frame)
    _emit(settlement.describe(state))
    if args.save and frame is not None:
        cv2.imencode(".png", frame)[1].tofile(str(args.save))
    home = None
    if args.image is None and args.apply and state.point:
        home = settlement.run(state, grab, lambda x, y: click(window, x, y), _emit)
    if args.json:
        payload = {**asdict(state), "returned_home": home}
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
    return 0 if state.point and home is not False else 1


def cmd_flow_report(args: argparse.Namespace) -> int:
    """战斗报告页：区分胜利、可重试和重试耗尽。"""
    import time

    import cv2
    import numpy as np

    from .capture.frame import Frame
    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.report import RETRY_BOX, Outcome, compact_texts, is_report, read_outcome
    from .flow.screens import load_book, read_texts
    from .tools.windows_ocr import OcrUnavailable

    book = load_book(Path(args.root))
    spec = book.spec(args.screen)
    region_boxes: dict[str, tuple[int, int, int, int]] = {}
    for sidecar in (Path(args.root) / args.screen).glob("*.roi.json"):
        roi_data = json.loads(sidecar.read_text(encoding="utf-8"))
        for region in roi_data.get("regions", []):
            b = region.get("bbox")
            if b and len(b) == 4:
                region_boxes[str(region["name"])] = (int(b[0]), int(b[1]), int(b[2]), int(b[3]))
        break

    def read_frame(frame: Any) -> dict[str, str]:
        try:
            texts = read_texts(spec, frame)
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用: {exc}")
            return {}
        return compact_texts(texts)

    def bgr(frame: Frame) -> Any:
        rgb = np.frombuffer(frame.pixels or b"", np.uint8).reshape(frame.height, frame.width, 3)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    def describe_result(img: Any) -> Outcome:
        result = read_outcome(img)
        if result.action == "retry":
            _emit(f"战斗失败，可重试，剩余 {result.remaining} 次")
        elif result.action == "exhausted":
            _emit("战斗失败，无重试按钮，等待最终结算")
        elif result.action == "victory":
            _emit("战斗通过")
        else:
            _emit("未能判定战斗结果，暂不点击")
        return result

    if args.image is not None:
        img = cv2.imdecode(np.fromfile(str(args.image), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _emit(f"错误: 读不到图片 {args.image}")
            return 1
        h, w = img.shape[:2]
        frame = Frame(width=w, height=h, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        compact = read_frame(frame)
        _emit("OCR: " + " | ".join(f"{k}={v!r}" for k, v in compact.items()))
        if not is_report(compact):
            _emit("不是战斗报告页")
            return 1
        return int(describe_result(img).action == "unclear")

    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except WindowNotFound as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    from .flow.plane_record import default_team_path
    from .run.updates import battle

    write_result = Path(args.state).resolve() == default_team_path().resolve()
    last_remaining = 3
    while True:
        deadline = active_time() + args.timeout
        while active_time() < deadline:
            frame = window.grab()
            compact = read_frame(frame)
            if is_report(compact):
                outcome = describe_result(bgr(frame))
                if outcome.action == "exhausted" and last_remaining != 1 and not args.no_click:
                    # 中途接管或按钮仍在淡入时，复核一次，不能直接放弃剩余机会。
                    time.sleep(0.6)
                    frame = window.grab()
                    if not is_report(read_frame(frame)):
                        continue
                    outcome = describe_result(bgr(frame))
                if outcome.action != "unclear":
                    break
            time.sleep(args.interval)
        else:
            _emit("等待超时，未能确认战斗结果")
            return 1
        if args.no_click:
            _emit("(--no-click) 未点击")
            return 0
        if outcome.action != "retry":
            break
        if outcome.remaining is None or outcome.remaining >= last_remaining:
            _emit("重试次数没有减少，停止重复操作")
            return 1
        last_remaining = outcome.remaining
        x, y, w, h = RETRY_BOX
        scale = frame.width / 2560
        click(window, round((x + w / 2) * scale), round((y + h / 2) * scale))
        _emit("已点重试，等待编队界面")
        if cmd_flow_form(args, retry_window=window) != 0:
            return 1
        if write_result:
            battle("retry", last_remaining, "unknown", _emit)
        _emit("重新等待本场战斗报告")

    scale = frame.width / max(1, spec.width)
    bx, by, bw, bh = region_boxes.get("sign_ocr_2") or spec.text_boxes().get("sign_ocr_2") or (0, 0, 0, 0)
    cx, cy = round((bx + bw / 2) * scale), round((by + bh / 2) * scale)
    _emit(f"点击确认 ({cx},{cy})")
    click(window, cx, cy)
    for _ in polls():
        after_frame = window.grab()
        after = read_frame(after_frame)
        if not is_report(after):
            break
    else:
        _emit("警告: 点击后战斗报告页仍在")
        return 1
    _emit("已点击确认，报告页已关闭")
    if write_result:
        battle(outcome.action, 0, "unknown", _emit)

    # 首领战报告退出 → 出现「图式通关奖励」页：同步推进本地记录的图式层数（1~4 → +1，第5层完成即结束）。
    from .flow import clearance, plane_record, settlement

    def grab_settlement() -> Any:
        return bgr(window.grab())

    exhausted = outcome.action == "exhausted"
    attempts = 12 if exhausted else 3
    for attempt in range(attempts):
        if after_frame.pixels is None:
            break
        bgr_after = bgr(after_frame)
        result = settlement.read(bgr_after)
        if result.page != "unknown":
            _emit(settlement.describe(result))
            return 0 if settlement.run(result, grab_settlement, lambda x, y: click(window, x, y), _emit) else 1
        if not exhausted and clearance.read_clearance_screen(bgr_after).page_ok:
            advance = plane_record.advance_plane_after_boss()
            _emit(advance.message)
            break
        if attempt + 1 < attempts:
            time.sleep(0.5)
            after_frame = window.grab()
    if exhausted:
        _emit("重试耗尽后未确认最终结算页，停止")
        return 1
    return 0


def cmd_flow_reward(args: argparse.Namespace) -> int:
    """拆包后的奖励选择页：读人格/EGO 卡（名称、等级、cost、稀有度、残片、确定蓝态），可点击探测。"""
    import time

    import cv2
    import numpy as np

    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow import rewardpick as rp

    def load(path: Any) -> Any:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)

    window = None
    if args.image is not None:
        bgr = load(args.image)
        if bgr is None:
            _emit(f"无法读取图片: {args.image}")
            return 1
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"找不到游戏窗口: {exc}")
            return 1

        def grab_bgr() -> Any:
            fr = window.grab()
            rgb = np.frombuffer(fr.pixels or b"", np.uint8).reshape(fr.height, fr.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        bgr = grab_bgr()

    def report_dialog(frame: Any) -> bool:
        from dataclasses import asdict

        from .flow.replace import read_replace_dialog

        dialog = read_replace_dialog(frame)
        if dialog is None:
            return False
        _emit(f"{dialog.describe()}，停止探测，未确认替换")
        if args.json:
            result = {"page_ok": False, "replace_dialog": asdict(dialog)}
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.save:
            cv2.imencode(".png", frame)[1].tofile(str(args.save))
        return True

    if report_dialog(bgr):
        return 1 if args.probe else 0

    from .flow import rewardprobe, sinnerpack
    from .run.updates import current

    apply = bool(getattr(args, "apply", False))
    if apply and (args.probe or window is None):
        _emit("执行选卡不能同时使用截图或探测")
        return 1
    requested = args.layout
    boss_header = None
    selected = None
    random_boss = args.boss_reward or requested == "boss"
    if apply or args.probe or random_boss:
        context = getattr(args, "node_context", None)
        selected = getattr(context, "selected_pack", None)
        if context is not None:
            context.selected_pack = None
        if selected and selected.level and selected.counts_known and not random_boss:
            pack_layout = rp.layout_for(selected.personas, selected.egos)
            if pack_layout:
                boss_header = sinnerpack.Header(selected.level, pack_layout, 0, 0)
                _emit(f"沿用选包结果 Lv{selected.level} {pack_layout.name}，复核等级和已选数字")
        def read_pack_header(frame: Any) -> sinnerpack.Header | None:
            if random_boss:
                return sinnerpack.read_boss_header(frame)
            return sinnerpack.read_header(frame, boss_header)

        actual = read_pack_header(bgr)
        if actual is None and apply:
            for _ in polls():
                bgr = grab_bgr()
                actual = read_pack_header(bgr)
                if actual is not None:
                    break
        if actual is None:
            _emit("未能核对卡包等级或领取数量，停止")
            return 1
        if boss_header is not None:
            if not boss_header.same_selection(actual):
                _emit(f"选包结果与画面不符，预期 {boss_header.report()}，实际 {actual.report()}")
                return 1
            if actual.level != boss_header.level:
                _emit(f"选包页 Lv{boss_header.level}，以奖励页 Lv{actual.level} 为准")
        boss_header = actual
        if requested not in ("boss", "auto", boss_header.layout.name):
            _emit("指定布局与实际名额不符")
            return 1
        requested = boss_header.layout.name
        _emit(f"卡包 {boss_header.report()}")
    pack_code = ""
    if boss_header is not None:
        pack_state = current()
        if (not selected and pack_state and pack_state.events
                and pack_state.events[-1].get("source") == "boss_pack"):
            pack_code = pack_state.boss_pack_choices.get(pack_state.plane - 1, "")
        if not pack_code:
            pack_code = sinnerpack.named_sinner(bgr, getattr(selected, "keyword", ""))
    if requested == "auto":
        best: tuple[int, Any, Any] | None = None
        for name in rp.LAYOUTS:
            lay = rp.LAYOUTS[name]
            sc = rp.read_reward_screen(bgr, layout=lay)
            score = (
                2 * sum(1 for c in sc.identities if c.candidates)
                + 2 * sum(1 for e in sc.egos if e.candidates)
                + sum(1 for c in sc.identities if c.name)
                + sum(1 for e in sc.egos if e.name)
            )
            if best is None or score > best[0]:
                best = (score, sc, lay)
        assert best is not None
        screen, layout = best[1], best[2]
    else:
        layout = rp.LAYOUTS[requested]
        screen = rp.read_reward_screen(bgr, layout=layout, read_selection=not apply, sinner_code=pack_code)

    recheck_ok = True
    original_frame = bgr
    if window is not None:
        bgr, screen, recheck_ok = rp.recheck_conflicts(
            bgr, screen, layout, grab_bgr, sleep=time.sleep, log=_emit,
            read_selection=not apply,
        )
    from .flow.elite import load_elite_weights

    order: list[int] = []
    if (boss_header is not None and bgr is not original_frame
            and sinnerpack.read_header(bgr, boss_header) != boss_header):
        _emit("首领卡包信息发生变化，停止")
        return 1
    if apply and window is not None and boss_header is not None and recheck_ok:
        if current() is None:
            _emit("缺少本局记录，未试选")
            return 1
        bgr = rewardprobe.resolve(bgr, boss_header, screen, grab_bgr,
                                  lambda x, y: click(window, x, y, managed=True), _emit)
    for line in screen.describe():
        _emit(line)
    if (screen.identities or boss_header is not None) and recheck_ok:
        ranking = load_elite_weights()
        ranks = {item.identity_id: i for i, item in enumerate(ranking.identities)}
        known = [(ranks[c.chosen.identity_id], c.slot) for c in screen.identities
                 if c.chosen and c.chosen.identity_id in ranks]
        order = [slot for _, slot in sorted(known)]
        _emit(f"已识别人格按获取优先级排列的卡位 {order}")
    from .flow import rewardplan

    boss_info = None
    plan = None
    if boss_header is not None and recheck_ok:
        state = current()
        boss_info = boss_header.report()
        if state:
            try:
                if screen.sinner_code:
                    _emit(f"罪人专属卡包 {screen.sinner_code}，最多领取一个人格，其余取残片")
                plan = rewardplan.decide(boss_header, screen, ranking, state)
                if apply and window is not None:
                    from .flow import reroll

                    boss = random_boss or bool(
                        not selected and state.events and state.events[-1].get("source") in ("boss_pack", "boss_growth")
                    )
                    bgr, screen, plan = reroll.run(
                        bgr, boss_header, screen, ranking, state, plan, grab_bgr,
                        lambda x, y: click(window, x, y), _emit, boss=boss,
                        probe_click=lambda x, y: click(window, x, y, managed=True),
                    )
                    order = plan.report()["identity_slots"]
                boss_info.update(plan.report())
            except ValueError as exc:
                plan = None
                _emit(f"无法生成完整方案，{exc}")
                if apply:
                    return 1
        elif not apply:
            boss_info.update(sinnerpack.recommendations(boss_header, screen, ranking))
        _emit(f"卡包推荐 {boss_info}")
    if args.json:
        payload = {
            **({"boss_pack": boss_info} if boss_header else {}),
            "layout": layout.name,
            "identity_order": order,
            "recheck_ok": recheck_ok if window is not None else None,
            "page_ok": screen.page_ok,
            "pack_level": screen.pack_level,
            "refresh_left": screen.refresh_left,
            "refresh_total": screen.refresh_total,
            "confirm_blue": screen.confirm_blue,
            "selected_text": screen.selected_text,
            "identities": [
                {
                    "slot": c.slot,
                    "label": c.label,
                    "name": c.name,
                    "level": c.level,
                    "cost": c.cost,
                    "shard": c.shard,
                    "shard_raw": c.shard_raw,
                    "generic": c.generic,
                    "shard_verified": c.shard_verified,
                    "candidates": [x.identity_id for x in c.candidates],
                }
                for c in screen.identities
            ],
            "egos": [
                {
                    "slot": e.slot,
                    "name": e.name,
                    "rarity": e.rarity,
                    "has_buttons": e.has_buttons,
                    "candidates": [x.ego_id for x in e.candidates],
                }
                for e in screen.egos
            ],
        }
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.save:
        cv2.imencode(".png", bgr)[1].tofile(str(args.save))
        _emit(f"截图已写入 {args.save}")

    if not recheck_ok:
        return 1
    if apply and boss_header is not None and window is not None:
        if plan is None:
            _emit("缺少本局记录或完整领取方案，停止选卡")
            return 1
        return int(not rewardplan.execute(plan, bgr.shape[1] / 2560, grab_bgr,
                                         lambda x, y: click(window, x, y), _emit))
    if window is None or not args.probe or not screen.page_ok:
        return 0 if screen.page_ok else 1

    header = sinnerpack.read_header(bgr)
    if not recheck_ok or header is None or header.layout != layout:
        _emit("试选前未通过卡包名额和布局核对")
        return 1
    for item in args.probe:
        kind, _, num = item.partition(":")
        if not num.isdigit():
            _emit(f"--probe 格式应为 identity:N 或 ego:N，收到 {item}")
            return 1
        rewardprobe.probe(header, kind, int(num), grab_bgr, lambda x, y: click(window, x, y, managed=True), _emit)
    return 0


@journal.guarded
def cmd_flow_elite(args: argparse.Namespace) -> int:
    """精锐奖励：选择 页：读替换/编入卡，按人格权重与残片经济给出决策。"""
    import time

    import cv2
    import numpy as np

    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow import elite, elitegrowth
    from .flow.replace import read_replace_dialog
    from .run.updates import Update, current

    def load(path: Any) -> Any:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)

    def parse_levels(raw: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for part in str(raw or "").split(","):
            if ":" not in part:
                continue
            key, val = part.split(":", 1)
            key, val = key.strip(), val.strip()
            if key and val.isdigit():
                out[key] = int(val)
        return out

    window = None
    if args.image is not None:
        bgr = load(args.image)
        if bgr is None:
            _emit(f"无法读取图片: {args.image}")
            return 1
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"找不到游戏窗口: {exc}")
            return 1

        def grab_bgr() -> Any:
            fr = window.grab()
            rgb = np.frombuffer(fr.pixels or b"", np.uint8).reshape(fr.height, fr.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        bgr = grab_bgr()

    if args.image is None:
        def grab_bgr_current() -> Any:
            assert window is not None
            fr = window.grab()
            rgb = np.frombuffer(fr.pixels or b"", np.uint8).reshape(fr.height, fr.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        grab_bgr = grab_bgr_current

    def elite_click(x: int, y: int) -> None:
        assert window is not None
        click(window, x, y, managed=True)

    def handle_elite_growth(frame: Any, *, from_choice: bool = False) -> int:
        from dataclasses import asdict

        from .run.state import RunState, default_path

        state = RunState.load() if default_path().exists() else None
        cards = elitegrowth.read_cards(frame, state)
        scores, growth_weights = elite.identity_scores(elite.load_elite_weights(
            strategy_name=args.strategy or None, weights_path=args.weights, acquisition=False,
        ))
        target = elitegrowth.choose(cards, state, scores, growth_weights)
        if target and target.mismatch:
            from dataclasses import replace as skip_card
            alternate = [skip_card(c, full=True) if c.mismatch and c.code == c.recorded_code else c for c in cards]
            target = elitegrowth.choose(alternate, state, scores, growth_weights)
            if target:
                _emit("首选卡残片与记录不符，改选可核对的其他人格")
        for c in cards:
            desc = "E.G.O 泛用残片，跳过" if c.full else f"罪人 {c.code or '未知'}，残片 {c.count}"
            _emit(f"卡位 {c.slot}  {desc}  本局编号 {c.recorded_code or '未知'}")
            if c.mismatch:
                _emit(f"卡位 {c.slot} 残片不符，本局记录 {c.recorded_count}，不改写记录")
        _emit(f"精锐成长目标 {target.code}" if target else "没有可核对的编队或可选目标，仅显示识别结果")
        if args.json:
            data = {
                "page_ok": True, "page": "elite_growth", "chosen": target.code if target else None,
                "cards": [dict(asdict(c), mismatch=c.mismatch, wastes_shards=c.wastes_shards) for c in cards],
            }
            if from_choice:
                data["choice"] = json.loads(args.json.read_text(encoding="utf8"))
            args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
        if args.save:
            cv2.imencode(".png", frame)[1].tofile(str(args.save))
        if window is None or not args.apply:
            return 0
        if not target or not state or target.mismatch or target.code != target.recorded_code:
            _emit("无法核对精锐残片目标，停止")
            return 1
        update = Update(state, "elite_growth")
        for card in cards:
            if card.full and card.recorded_code:
                update.state.sinner(card.recorded_code).identity.observe_generic()
        update.shards(target.code, elite.GROWTH_SHARDS)
        if not update.commit(_emit, pending=True):
            return 1
        elite_click(*target.center)
        selected = wait_frame(grab_bgr, lambda img: img.shape == frame.shape and elitegrowth.on_page(img))
        if selected is None:
            _emit("未能复核精锐成长页，停止")
            return 1
        x, y, bw, bh = elitegrowth.BUTTON
        ratio = selected.shape[1] / 2560
        journal.sent()
        confirm = (round((x + bw // 2) * ratio), round((y + bh // 2) * ratio))
        elite_click(*confirm)
        retry = elite.retry_pair(grab_bgr, elitegrowth.on_page, elite_click, target.center, confirm, _emit)
        return 0 if journal.verify(retry, _emit) else 1

    if elitegrowth.on_page(bgr):
        return handle_elite_growth(bgr)

    screen = elite.read_elite_screen(bgr)
    for line in screen.describe():
        _emit(line)
    for card_name, card in (
        [("当前人格", screen.current), ("编入", screen.enlist)]
        + [(f"待选 g{c.slot}", c) for c in screen.replacements]
    ):
        if card.candidates and len(card.candidates) > 1:
            ids = ",".join(c.identity_id for c in card.candidates)
            _emit(f"[读取错误] {card_name} 名称“{card.name}”候选不唯一({ids})，取最相近的 "
                  f"{card.candidates[0].identity_id}（继续，不暂停）")
        elif not card.candidates:
            _emit(f"[读取错误] {card_name} 名称“{card.name}”未匹配到人格，按 unknown 跳过")

    team_ids = [x.strip() for x in str(args.team or "").split(",") if x.strip()]
    weights = elite.load_elite_weights(strategy_name=args.strategy or None, weights_path=args.weights)
    capacity = args.capacity
    if capacity is None:
        from .flow import plane_record

        recorded_plane = plane_record.recorded_plane()
        if recorded_plane is not None:
            capacity = plane_record.team_limit_for_plane(recorded_plane)
            _emit(f"按图式记录推断编入上限: 第 {recorded_plane} 图式 → {capacity}")
    team_levels = parse_levels(args.team_levels)
    team_costs = parse_levels(args.team_costs)
    saved_team = current() if window is not None else None
    if saved_team and not team_ids:
        for member in saved_team.enlisted:
            slot = member.identity
            if slot.identity_id:
                team_ids.append(slot.identity_id)
                if slot.sync:
                    team_levels.setdefault(slot.identity_id, slot.sync)
                if slot.cost is not None:
                    team_costs.setdefault(slot.identity_id, slot.cost)
    ctx = elite.build_context(
        weights=weights, team_ids=team_ids, capacity=capacity, team_levels=team_levels,
        plane=saved_team.plane if saved_team else 0,
    )
    for cid, ccost in team_costs.items():
        elite.apply_display_cost(ctx, cid, ccost)
    if saved_team:
        held_ids = [m.identity.identity_id for m in saved_team.enlisted if m.identity.identity_id]
        if elite.resolve_current_from_team(screen, held_ids):
            _emit(f"按本局编队确认精锐替换原人格：{screen.current.label()}")
        else:
            screen.current.candidates = []
            _emit("无法核实原人格，跳过精锐第一项")
        recruit = screen.enlist.chosen()
        if not recruit or ((screen.enlist_limit or (capacity and len(held_ids) >= capacity))
                           and not any(cid[1:3] == recruit.sinner for cid in held_ids)):
            screen.enlist.valid = False
            _emit("编入目标不明确或需跨罪人移除队员，改在可执行奖励中选择")

    decision = elite.decide_elite(
        screen, ctx, enlist_old_level=args.enlist_old_level, enlist_new_level=args.enlist_new_level
    )
    for line in decision.describe():
        _emit(line)

    if args.json:
        payload = {
            "page_ok": screen.page_ok,
            "confirm_blue": screen.confirm_blue,
            "layout": screen.candidate_layout,
            "common_sinner": screen.common_sinner,
            "current": {
                "name": screen.current.name,
                "cost": screen.current.cost,
                "candidates": [c.identity_id for c in screen.current.candidates],
            },
            "replacements": [
                {
                    "slot": c.slot,
                    "name": c.name,
                    "cost": c.cost,
                    "candidates": [x.identity_id for x in c.candidates],
                }
                for c in screen.replacements
            ],
            "enlist": {
                "name": screen.enlist.name,
                "cost": screen.enlist.cost,
                "candidates": [x.identity_id for x in screen.enlist.candidates],
                "limit": screen.enlist_limit,
            },
            "decision": {
                "option": decision.option,
                "target_slot": decision.target_slot,
                "replace_id": decision.replace_id,
                "enlist_id": decision.enlist_id,
                "replace_gain": decision.replace_gain,
                "enlist_gain": decision.enlist_gain,
                "blocked_replace": decision.blocked_replace,
                "blocked_enlist": decision.blocked_enlist,
                "enlist_remove_id": decision.enlist_remove_id,
                "enlist_old_level": decision.enlist_old_level,
                "enlist_new_level": decision.enlist_new_level,
                "enlist_refund": decision.enlist_refund,
                "enlist_shard_delta": decision.enlist_shard_delta,
                "enlist_needs_dialog": decision.enlist_needs_dialog,
                "reasons": decision.reasons,
            },
        }
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.save:
        cv2.imencode(".png", bgr)[1].tofile(str(args.save))
        _emit(f"截图已写入 {args.save}")

    if window is None or not args.apply or not screen.page_ok:
        return 0 if screen.page_ok else 1

    scale = bgr.shape[1] / 2560.0
    boxes = elite.PAGE_BOXES

    def confirm_with_retry(dec: elite.EliteDecision, *, mark_sent: bool = False) -> Any:
        if dec.option == "replace":
            card = elite.target_center(screen, dec)
            if card is None:
                return None
        else:
            key = dec.option if dec.option in boxes else "growth"
            x, y, w, h = elite.panel_rect(boxes[key]) if screen.compact_layout else boxes[key]
            card = (round((x + w // 2) * scale), round((y + int(h * .55)) * scale))
        cx, cy, cw, ch = boxes["confirm"]
        confirm = (round((cx + cw // 2) * scale), round((cy + ch // 2) * scale))

        def same(frame: Any) -> bool:
            title, compact = elite.page_title(frame)
            return bool(title and compact == screen.compact_layout)

        elite_click(*card)
        if wait_frame(grab_bgr, same) is None:
            return None
        if mark_sent:
            journal.sent()
        elite_click(*confirm)
        retry = elite.retry_pair(grab_bgr, same, elite_click, card, confirm, _emit)
        frame = None
        for _ in polls(.65):
            frame = retry()
            if not same(frame) or read_replace_dialog(frame):
                return frame
        return frame

    if not saved_team:
        _emit("缺少本局编队，未执行精锐奖励")
        return 1
    def write_exchange(dec: elite.EliteDecision) -> bool:
        previous = screen.current.chosen()
        if not previous or not saved_team or not elite.target_center(screen, dec):
            return False
        exchange = Update(saved_team, "elite_replace")
        exchange.identity(dec.replace_id, None, old=previous.identity_id, exchange=True)
        return exchange.commit(_emit, pending=True)

    active = decision
    if active.option == "replace" and not write_exchange(active):
        return 1
    update = Update(saved_team, "elite_enlist")
    if active.option == "enlist":
        recruit = screen.enlist.chosen()
        if not recruit or (active.enlist_remove_id and active.enlist_remove_id[1:3] != recruit.sinner):
            _emit("未确认编入人格或跨罪人替换对象，停止")
            return 1
        if not active.enlist_needs_dialog:
            update.identity(active.enlist_id, active.enlist_new_level)
            if not update.commit(_emit, pending=True):
                return 1
    bgr = confirm_with_retry(active, mark_sent=active.option == "enlist" and not active.enlist_needs_dialog)
    if bgr is None:
        _emit("未能复核精锐页，停止")
        return 1

    if active.option == "enlist" and active.enlist_needs_dialog:
        old_slot = saved_team.sinner(active.enlist_id[1:3]).identity
        if not active.enlist_remove_id or old_slot.identity_id != active.enlist_remove_id:
            _emit("精锐第二项替换前人格与本局记录不符，停止")
            return 1
        dlg = read_replace_dialog(bgr)
        if not dlg or dlg.kind != "identity" or not dlg.new_level or not (dlg.old_level or old_slot.sync):
            for _ in polls():
                bgr = grab_bgr()
                dlg = read_replace_dialog(bgr)
                if dlg and dlg.kind == "identity" and dlg.new_level and (dlg.old_level or old_slot.sync):
                    break
        if not dlg or dlg.kind != "identity" or not dlg.new_level or not (dlg.old_level or old_slot.sync):
            _emit("精锐第二项替换类型或同步等级未确认，停止")
            return 1
        _emit(dlg.describe())
        old_level = dlg.old_level or old_slot.sync
        if dlg.old_level is None:
            _emit(f"左卡等级未读清，按原人格记录 Lv{old_level} 计算返还")
        elif old_slot.sync != old_level:
            _emit(f"原人格记录 Lv{old_slot.sync}，按弹窗左卡 Lv{old_level} 计算返还")
        final = elite.decide_elite(
            screen, ctx, enlist_old_level=old_level, enlist_new_level=dlg.new_level
        )
        for line in final.describe():
            _emit(line)
        if final.option == "enlist" and not final.blocked_enlist:
            if final.enlist_id != active.enlist_id or final.enlist_remove_id != active.enlist_remove_id:
                _emit("精锐第二项替换对象发生变化，停止")
                return 1
            update.elite_replacement(final.enlist_id, final.enlist_remove_id, old_level, dlg.new_level)
            change = update.changes[-1]
            _emit(f"精锐第二项替换，原有 {old_slot.shards} + 返还 {change['refund']} 残片，"
                  f"新卡 Lv{dlg.new_level} → Lv{change['sync']}，剩余 {change['shards']}")
            if not update.commit(_emit, pending=True):
                return 1
            journal.sent()
            if not journal.confirm_replacement(dlg, lambda x, y: click(window, x, y), _emit):
                _emit("精锐第二项替换目标未核实，停止")
                return 1
            active = final
        else:
            if dlg.cancel_center is None:
                _emit("替换弹窗未找到取消按钮，停止")
                return 1
            _emit(f"重新评估后改选 {final.option}，取消替换弹窗")
            click(window, *dlg.cancel_center)
            bgr = wait_frame(grab_bgr, lambda img: not read_replace_dialog(img)
                             and elite.read_elite_screen(img).page_ok)
            if bgr is None:
                _emit("取消替换后未返回精锐页，停止")
                return 1
            screen_fb = elite.read_elite_screen(bgr)
            for line in screen_fb.describe():
                _emit(line)
            if not screen_fb.page_ok or read_replace_dialog(bgr) is not None:
                _emit("取消后未返回精锐页，停止")
                return 1
            fb = final
            if fb.option == "enlist":
                fb.option = "replace" if fb.replace_gain > 0 else "growth"
            if fb.option == "replace" and not write_exchange(fb):
                return 1
            bgr = confirm_with_retry(fb)
            if bgr is None:
                _emit("改选后未能复核精锐页，停止")
                return 1
            active = fb

    if active.option == "growth":
        if not elitegrowth.on_page(bgr):
            bgr = wait_frame(grab_bgr, elitegrowth.on_page)
        if bgr is None:
            _emit("未确认精锐残片成长页，停止")
            return 1
        return handle_elite_growth(bgr, from_choice=True)

    verify_grab = grab_bgr
    if active.option == "replace":
        if not elite.is_replace_detail(bgr):
            bgr = wait_frame(grab_bgr, elite.is_replace_detail)
        if bgr is None:
            _emit("未确认替换详情页，停止")
            return 1
        cards = elite.read_detail_cards(bgr, screen.common_sinner)
        for card in cards:
            _emit(f"详情 {card.slot} {card.name} cost={card.cost} → {card.label()}")
        pt, read_errors = elite.detail_target_with_fallback(screen, active, cards)
        for read_error in read_errors:
            _emit(f"[读取错误] {read_error}（继续按位置处理，不暂停）")
        if pt is None:
            pt = elite.replace_detail_center(bgr, active.target_slot, bgr.shape[1] / 2560.0)
            if pt is None:
                _emit("[读取错误] 替换详情页无法定位待选卡位置，跳过选卡直接确认（不暂停）")
            else:
                _emit("[读取错误] 详情读卡失败，按主页面位置兜底点选目标卡（不暂停）")
        if pt is not None:
            elite_click(*pt)
            time.sleep(0.9)
            bgr = grab_bgr()
            if not elite.is_replace_detail(bgr):
                _emit("[读取错误] 选卡后页面变化（不暂停，继续确认）")
        journal.sent()
        confirm = elite.detail_confirm_center(bgr.shape[1] / 2560.0)
        elite_click(*confirm)
        if pt is not None:
            verify_grab = elite.retry_pair(grab_bgr, elite.is_replace_detail, elite_click, pt, confirm, _emit)
        time.sleep(1.2)
        bgr = grab_bgr()
    if journal.pending().exists():
        if not journal.verify(verify_grab, _emit, lambda x, y: click(window, x, y)):
            return 1
        bgr = grab_bgr()
    if read_replace_dialog(bgr) is not None or elite.is_replace_detail(bgr):
        _emit("仍有未处理的替换弹窗或详情页，停止")
        return 1
    screen3 = elite.read_elite_screen(bgr)
    _emit(f"已点击确认 → 仍在精锐奖励页={screen3.page_ok} 仍为替换详情页={elite.is_replace_detail(bgr)}")
    if args.save:
        cv2.imencode(".png", bgr)[1].tofile(str(args.save))
    if screen3.page_ok:
        return 1
    return 0


def cmd_flow_event(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    import cv2
    import numpy as np

    from .capture.input import click, drag
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow import elite, event, temptation

    if args.image is not None:
        frame = cv2.imdecode(np.fromfile(args.image, np.uint8), cv2.IMREAD_COLOR)
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"找不到游戏窗口 {exc}")
            return 1

        def grab() -> Any:
            shot = window.grab()
            rgb = np.frombuffer(shot.pixels or b"", np.uint8).reshape(shot.height, shot.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        frame = grab()

    if frame is not None and temptation.decline_dialog(frame):
        _emit("诱惑第 4 项确认页")
        if args.image is not None or not args.apply:
            return 0
        return 0 if temptation.finish_decline(grab, lambda x, y: click(window, x, y), _emit, frame) else 1
    if frame is not None and temptation.on_page(frame):
        _, weights = elite.identity_scores(elite.load_elite_weights(acquisition=False))
        dec = temptation.decide(frame, weights)
        old = dec.old.name if dec.old else "未识别"
        new = dec.new.name if dec.new else "未识别"
        if dec.old is None or dec.new is None:
            _emit("诱惑第 3 项人格名称不完整，按新增人格跳过，选择第 4 项")
        else:
            _emit(f"诱惑 {old}（{dec.old_weight}）→ {new}（{dec.new_weight}），选择第 {dec.card} 项")
        if args.json:
            args.json.write_text(json.dumps({"page": "temptation", **asdict(dec)}, ensure_ascii=False,
                                            indent=2), encoding="utf8")
        if args.save:
            cv2.imencode(".png", frame)[1].tofile(str(args.save))
        if args.image is not None or not args.apply:
            return 0
        return 0 if temptation.run(frame, dec, weights, grab, lambda x, y: click(window, x, y), _emit) else 1
    if getattr(args, "temptation_only", False):
        _emit("未识别诱惑页，停止")
        return 1

    state = event.read(frame, args.event_kind)
    _emit(f"事件 {state.title}  动作 {state.action}  选项 {state.label}  位置 {state.point}")
    if args.json:
        args.json.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf8")
    if args.save and frame is not None:
        cv2.imencode(".png", frame)[1].tofile(str(args.save))
    if state.action == "stop":
        _emit("未识别可安全退出的事件选项，停止")
        return 1
    if args.image is not None or not args.apply:
        return 0
    ok = event.run(state, grab, lambda x, y: click(window, x, y),
                   lambda x, y, u, v: drag(window, x, y, u, v), _emit, kind=args.event_kind)
    if not ok:
        _emit("事件未按预期切换，停止操作")
    return 0 if ok else 1


@journal.guarded
def cmd_flow_clearance(args: argparse.Namespace) -> int:
    """图式通关奖励页：按所处图式选 card_1/card_2 → 点确认进入下一页。"""

    import time

    import cv2
    import numpy as np

    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow import clearance, growth, rest, rewardpick, sinnerpack

    def load(path: Any) -> Any:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR)

    window = None
    if args.image is not None:
        bgr = load(args.image)
        if bgr is None:
            _emit(f"无法读取图片: {args.image}")
            return 1
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"找不到游戏窗口: {exc}")
            return 1

        def grab_bgr() -> Any:
            fr = window.grab()
            rgb = np.frombuffer(fr.pixels or b"", np.uint8).reshape(fr.height, fr.width, 3)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        bgr = grab_bgr()

    card = clearance.choice_card_for_plane(args.plane)
    if card is None and not (getattr(args, "rest_only", False) and args.plane == 5):
        _emit(f"未知图式 {args.plane}：仅支持第 1~4 图式（1/4 选 card_2，2/3 选 card_1）")
        return 1

    from .run.updates import Update, current

    def handle_growth(frame: Any, layout: growth.Layout, balance: int | None = None) -> int:
        from dataclasses import asdict, replace

        from .app import paths
        from .app.config import runtime_config
        from .flow import elite
        from .run.state import RunState, default_path

        cfg = runtime_config(paths.root())
        if layout == growth.BOSS:
            priority = args.priority_sinner
            if priority is None and default_path().exists():
                priority = RunState.load().priority_sinner
            if priority is None:
                priority = cfg.priority.sinner if cfg.priority else ""
        else:
            priority = ""
        state = current()
        costs: dict[str, int] = {}
        if layout in (growth.SHARDS, growth.REST) and state and state.plane == args.plane:
            roster = {m.sinner: (m.identity.identity_id or "", m.identity.identity or "") for m in state.enlisted}
            visible = growth.shard_cards(frame, roster, layout)
            if visible is None and window is not None and args.apply:
                _emit("等待所有已编入罪人卡面显示完整，再核对红色感叹号")
                frame = wait_frame(grab_bgr, lambda img: growth.on_page(img, layout)
                                   and growth.shard_cards(img, roster, layout) is not None)
                if frame is not None:
                    visible = growth.shard_cards(frame, roster, layout)
            if not visible:
                _emit("休整成长界面未能核对全部已编入卡面")
                return 1
            if layout == growth.SHARDS:
                costs = rest.affordable_upgrades(state, balance)
                visible = [c for c in visible if c.sinner in costs]
            if layout == growth.SHARDS and all(c.status == "blocked" for c in visible):
                if window is None or not args.apply:
                    _emit("泛用残片页全部禁选，将返回休整")
                    return 0
                return rest.ALL_BLOCKED
            cards = visible
        else:
            cards = growth.read_cards(frame, layout)
        scores, weights = elite.identity_scores(elite.load_elite_weights(strategy_name=cfg.strategy, acquisition=False))
        sync_levels: dict[str, int] = {}
        if state and (state.plane == args.plane or (layout == growth.BOSS and state.plane == args.plane + 1)):
            for member in state.enlisted:
                slot = member.identity
                if slot.identity_id and slot.sync is not None:
                    sync_levels[slot.identity_id] = slot.sync
        frontline: frozenset[str] = frozenset()
        if state and args.plane == state.plane and layout in (growth.SHARDS, growth.REST):
            if state.plane == 5:
                frontline = frozenset(m.sinner for m in state.enlisted if m.identity.active)
            for c in cards:
                weights.setdefault(c.identity_id, 0)
                scores.setdefault(c.identity_id, -100000)
            cards = [replace(c, status="unavailable") if (
                c.status != "blocked" and (c.identity_id not in sync_levels
                or sync_levels[c.identity_id] >= state.sinner(c.sinner).identity.sync_cap
                or not growth.level_matches(c, sync_levels[c.identity_id]))) else c for c in cards]
        elif state:
            cards = [replace(c, status="blocked") if state.sinner(c.sinner).identity.sync_cap == 3 else c
                     for c in cards]
        target = growth.choose(cards, priority, weights, scores, levels=sync_levels,
                               limit=2 if layout == growth.BOSS else 3, frontline=frontline)
        if layout == growth.BOSS:
            rule, page_name = f"首领成长，优先罪人 {priority or '未设置'}", "boss_growth"
        elif layout == growth.SHARDS:
            rule, page_name = "使用泛用残片，按当前人格权重", "rest_shards"
        else:
            rule, page_name = "休整成长，按当前人格权重", "rest_growth"
        if frontline:
            rule += f"，优先前排 {sorted(frontline)}"
        _emit(f"{rule}，禁选 {[c.sinner for c in cards if c.status == 'blocked']}")
        if args.json:
            result = {
                "page_ok": True, "page": page_name,
                "plane": args.plane, "priority_sinner": priority, "chosen": target.sinner if target else None,
                "cards": [dict(asdict(c), weight=weights.get(c.identity_id),
                               recorded_level=sync_levels.get(c.identity_id)) for c in cards],
            }
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        if args.save:
            cv2.imencode(".png", frame)[1].tofile(str(args.save))
        if target is None:
            _emit("无可升级目标或无法确定人格权重，停止")
            return 1
        recorded = sync_levels.get(target.identity_id)
        if recorded is None:
            _emit("缺少当前人格等级记录，跳过等级排序，画面仅核对升级关系")
        if not growth.level_matches(target, recorded):
            _emit(f"{target.sinner} 等级核对失败，记录 {recorded}，画面 {target.level} → {target.target}")
            return 1
        _emit(f"成长目标 {target.sinner} {target.name} 记录 {recorded}，画面 {target.level} → {target.target}")
        if window is None or not args.apply:
            return 0
        if layout == growth.BOSS and args.plane != 1:
            return 1
        if not state or recorded is None:
            _emit("缺少可核对的本局记录，未提交成长")
            return 1
        update = Update(state, page_name)
        if layout == growth.SHARDS and target.sinner not in costs:
            _emit("无法核实泛用残片缺口，停止")
            return 1
        update.growth(target.sinner, target.identity_id, spend=layout == growth.SHARDS)
        if layout == growth.SHARDS:
            update.changes[0]["spent"] = costs[target.sinner]
        button = clearance.CONFIRM_BOX if layout == growth.BOSS else layout.button
        if not update.commit(_emit, pending=True):
            return 1
        click(window, *target.center)
        selected = wait_frame(grab_bgr, lambda img: growth.on_page(img, layout))
        if selected is None:
            _emit("未能复核成长页，停止")
            return 1
        journal.sent(balance=balance)
        click(window, *rest.center(selected, button))
        if layout == growth.SHARDS:
            return 0  # prepare_fifth 核对余额后结束预写。
        return 0 if journal.verify(grab_bgr, _emit) else 1

    def handle_sinnerpack(frame: Any) -> int:
        from .app import paths
        from .app.config import runtime_config
        from .flow import elite
        from .run.state import RunState, default_path

        if args.plane not in (2, 3, 4):
            _emit("未确认当前图式的罪人卡包页，停止")
            return 1
        cfg = runtime_config(paths.root())
        state = RunState.load() if default_path().exists() else None
        raw = elite.load_elite_weights(strategy_name=cfg.strategy, acquisition=False)
        plan = sinnerpack.make_plan(raw, cfg, state)
        code = plan.choose(args.plane)
        if not code:
            _emit("罪人卡包目标不足，停止")
            return 1
        if state is None:
            _emit("缺少 current.json，仅按未持有预览")
        ratio = frame.shape[1] / 2560
        point = sinnerpack.center(sinnerpack.CARD_BOXES[code], ratio)
        confirm = sinnerpack.center(sinnerpack.CONFIRM, ratio)
        _emit(f"第 {args.plane} 图式罪人卡包，选择 {code} 号，位置 {point}")
        if args.json:
            result = {
                "page_ok": True, "page": "sinner_pack", "plane": args.plane, "chosen": code,
                "priority_identity": plan.priority, "has_run_state": state is not None,
                "card_center": point, "confirm_center": confirm,
                "targets": [{"id": x.identity_id, "sinner": plan.sinners[x.identity_id],
                             "weight": x.weight, "owned": x.identity_id in plan.owned} for x in plan.targets],
            }
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        if args.save:
            cv2.imencode(".png", frame)[1].tofile(str(args.save))
        if window is None or not args.apply:
            return 0
        if state is None or args.plane in plan.selected:
            _emit("本局记录缺失或该层已选包，停止")
            return 1
        update = Update(state, "boss_pack")
        update.state.boss_pack_choices[args.plane] = code
        update.changes.append({"reward_plane": args.plane, "sinner": code})
        if not update.commit(_emit, pending=True):
            return 1
        latest = update.state
        click(window, *point)
        selected = wait_frame(grab_bgr, sinnerpack.on_page)
        if selected is None:
            _emit("未能复核罪人卡包页，停止")
            return 1
        journal.sent()
        click(window, *confirm)
        after_pack = wait_frame(grab_bgr, lambda img: sinnerpack.read_boss_header(img) is not None
                                and not sinnerpack.on_page(img))
        header = sinnerpack.read_header(after_pack) if after_pack is not None else None
        if header is None:
            _emit("首领卡包等级或领取数量未确认，停止读卡")
            return 1
        journal.finish(True, _emit)
        _emit(f"首领卡包 {header.report()}")
        content = rewardpick.read_reward_screen(after_pack, layout=header.layout, read_selection=False,
                                                 sinner_code=code)
        if not content.page_ok:
            _emit("未确认进入卡包内容页，已记录选包，请核对")
            return 1
        checked, content, ok = rewardpick.recheck_conflicts(
            after_pack, content, header.layout, grab_bgr, sleep=time.sleep, log=_emit,
            read_selection=False,
        )
        if not ok or (checked is not after_pack and sinnerpack.read_header(checked) != header):
            _emit("首领卡包复核未通过，停止选择内容")
            return 1
        ranked = sinnerpack.make_plan(raw, cfg, latest).effective(raw)
        from .flow import rewardplan

        try:
            content.sinner_code = code
            info = {**header.report(), **rewardplan.decide(header, content, ranked, latest).report()}
        except ValueError as exc:
            _emit(f"首领选包已完成，卡包内容尚不能自动领取，{exc}")
            info = header.report()
        _emit(f"首领卡包推荐 {info}")
        if args.json:
            result["boss_pack"] = info
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
        return 0

    if getattr(args, "rest_only", False):
        fifth = args.plane == 5
        stage = rest.page(bgr, fifth=fifth)
        _emit(f"休整页 {stage or '未识别'}")
        if stage == "rest_growth":
            return handle_growth(bgr, growth.REST)
        if stage not in ("rest_start", "rest_extra", "rest_selected", "rest_warning", "rest_exchange", "rest_shards"):
            return 1
        if window is None or not args.apply:
            if stage == "rest_shards":
                return handle_growth(bgr, growth.SHARDS)
            preview: dict[str, Any] = {"page": stage, "plane": args.plane}
            if fifth and stage in ("rest_start", "rest_selected"):
                preview.update(ego=rest.balance(bgr, rest.EGO), shards=rest.balance(bgr, rest.PERSONAL))
                _emit(f"E.G.O 泛用残片 {preview['ego']}，人格泛用残片 {preview['shards']}")
            if args.save:
                cv2.imencode(".png", bgr)[1].tofile(str(args.save))
            if args.json:
                Path(args.json).write_text(json.dumps(preview), encoding="utf8")
            return 0
        if fifth and stage in ("rest_start", "rest_exchange", "rest_shards"):
            bgr = rest.prepare_fifth(
                bgr, stage, grab_bgr, lambda x, y: click(window, x, y),
                lambda img, amount: handle_growth(img, growth.SHARDS, amount), _emit,
            )
            if bgr is None:
                _emit("第 5 层残片操作未完成，停止")
                return 1
            stage = "rest_start"
        if stage == "rest_extra" or (stage == "rest_start" and rest.overflow(bgr)):
            _emit("成长项不可选，改选第三项额外投掷")
            return 0 if rest.take_extra(bgr, stage, grab_bgr, lambda x, y: click(window, x, y)) else 1
        frame = rest.advance(bgr, stage, grab_bgr, lambda x, y: click(window, x, y, managed=True))
        if frame is None:
            _emit("休整页未按预期切换，停止")
            return 1
        return handle_growth(frame, growth.REST)

    if card is None:
        return 1
    if sinnerpack.on_page(bgr):
        return handle_sinnerpack(bgr)
    if growth.on_page(bgr, growth.BOSS):
        return handle_growth(bgr, growth.BOSS) if args.plane == 1 else 1
    if growth.on_page(bgr, growth.REST):
        return handle_growth(bgr, growth.REST)
    screen = clearance.read_clearance_screen(bgr)
    _emit(f"页面: 图式通关奖励页={screen.page_ok} | 标题={screen.title!r} | 确认={screen.confirm_text!r}")
    if window is not None and args.apply and screen.page_ok:
        # 幂等：若 flow-report 已在首领报告退出时推进过，这里不会重复 +1。
        from .flow import plane_record

        if args.plane in (2, 3, 4):
            from .run.state import RunState, default_path

            if not default_path().is_file() or args.plane in RunState.load().boss_pack_choices:
                _emit("本局记录缺失或该层已选包，不点击基础奖励")
                return 1
        advance = plane_record.advance_plane_after_boss(args.plane)
        _emit(advance.message)
    if not screen.page_ok and not args.force:
        return 1
    scale = bgr.shape[1] / 2560.0
    cc = clearance.card_center(card, scale)
    dc = clearance.confirm_center(scale)
    _emit(f"第 {args.plane} 图式 → 选择 card_{card} 中心 {cc}，确认按钮中心 {dc}")
    _emit(f"确认蓝态={screen.confirm_blue} (depth={screen.blue_depth:.1f}, frac={screen.blue_frac:.2f})")
    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "page_ok": screen.page_ok,
                    "title": screen.title,
                    "confirm_text": screen.confirm_text,
                    "confirm_blue": screen.confirm_blue,
                    "plane": args.plane,
                    "card": card,
                    "card_center": list(cc),
                    "confirm_center": list(dc),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    if args.save:
        cv2.imencode(".png", bgr)[1].tofile(str(args.save))
    if window is None or not args.apply:
        return 0

    def grab() -> Any:
        fr = window.grab()
        rgb = np.frombuffer(fr.pixels or b"", np.uint8).reshape(fr.height, fr.width, 3)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    click(window, *cc)
    for _ in polls():
        screen2 = clearance.read_clearance_screen(grab())
        if screen2.page_ok:
            break
    else:
        _emit("未能复核奖励页，停止")
        return 1
    x, y = dc
    click(window, round(x), round(y))
    bgr = wait_frame(grab, lambda img: growth.on_page(img, growth.BOSS) if args.plane == 1
                     else sinnerpack.on_page(img))
    if bgr is None:
        _emit("通关奖励后续页面等待超时")
        return 1
    if args.plane == 1:
        if not growth.on_page(bgr, growth.BOSS):
            _emit("未识别到通关奖励成长页，停止")
            return 1
        return handle_growth(bgr, growth.BOSS)
    if not sinnerpack.on_page(bgr):
        _emit("未确认进入罪人卡包页，停止")
        return 1
    return handle_sinnerpack(bgr)


def cmd_flow_pack(args: argparse.Namespace) -> int:
    """卡包选择页：OCR 判定 → 读前后排 → 刷新策略 → 选包 → 点卡 → 拆开卡包。"""
    import time

    import cv2
    import numpy as np

    from .capture.frame import Frame
    from .capture.input import click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.pack import describe_screen, on_pack_page, read_pack_screen, run_pack_flow
    from .flow.screens import load_book, read_texts
    from .tools.windows_ocr import OcrUnavailable

    book = load_book(Path(args.root))
    spec = book.spec(args.screen)

    def page_texts(frame: Any) -> tuple[str, str]:
        try:
            texts = read_texts(spec, frame)
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用: {exc}")
            return "", ""
        t1 = "".join(texts.get("sign_ocr_1", "").split())
        t2 = "".join(texts.get("sign_ocr_2", "").split())
        _emit(f"OCR: sign_ocr_1={t1!r} | sign_ocr_2={t2!r}")
        return t1, t2

    def is_pack_page(t1: str, t2: str) -> bool:
        return "刷新" in t1 and "拆开卡包" in t2

    def frame_bgr(frame: Any) -> Any:
        if frame.pixels is None:
            return None
        return np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)[:, :, ::-1].copy()

    from .flow.elite import load_elite_weights

    order = load_elite_weights(acquisition=False).packs
    if args.image is not None:
        img = cv2.imdecode(np.fromfile(str(args.image), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _emit(f"错误: 读不到图片 {args.image}")
            return 1
        h, w = img.shape[:2]
        frame = Frame(width=w, height=h, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        t1, t2 = page_texts(frame)
        if not args.force and not is_pack_page(t1, t2) and not on_pack_page(img):
            _emit("不是卡包选择页")
            return 1
        screen = read_pack_screen(img)
        for line in describe_screen(screen, order):
            _emit(line)
        return 0

    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except WindowNotFound as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    frame = window.grab()
    t1, t2 = page_texts(frame)
    if not args.force and not is_pack_page(t1, t2) and not on_pack_page(frame_bgr(frame)):
        _emit("不是卡包选择页")
        return 1
    bgr0 = frame_bgr(frame)
    if bgr0 is None:
        _emit("错误: 截图没有像素数据")
        return 1
    scale = frame.width / 2560.0

    def grab_bgr() -> Any:
        fr = window.grab()
        out = frame_bgr(fr)
        return out

    def click_xy(x: int, y: int) -> None:
        click(window, round(x * scale), round(y * scale), managed=y < 900 or y > 1200)

    def still_on_page(bgr: Any) -> bool:
        hh, ww = bgr.shape[:2]
        fr = Frame(width=ww, height=hh, pixels=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).tobytes())
        a1, a2 = page_texts(fr)
        return is_pack_page(a1, a2) or on_pack_page(bgr)

    from .flow import plane_record

    if not args.dry_run and journal.pending().exists():
        _emit("仍有待核实的预写，停止选包")
        return 1
    result = run_pack_flow(
        grab_bgr,
        click_xy,
        plane=args.plane or plane_record.recorded_plane() or 0,
        boss=args.boss_reward,
        sleep=time.sleep,
        log=_emit,
        dry_run=args.dry_run,
        max_refresh=args.max_refresh,
        order=order,
        still_on_page=still_on_page,
    )
    context = getattr(args, "node_context", None)
    if context is not None and result.get("ok") and not args.dry_run:
        context.selected_pack = result.get("picked")
    if args.save and result.get("ok"):
        after = grab_bgr()
        if after is not None:
            cv2.imencode(".png", after)[1].tofile(str(args.save))
            _emit(f"截图已写入 {args.save}")
    return 0 if result.get("ok") else 1


def cmd_flow_form(args: argparse.Namespace, *, retry_window: Any = None) -> int:
    """编队页：重置选择 → 按权重顺序点卡 → 核对人数 → 开始战斗。"""
    import time
    from dataclasses import replace

    import numpy as np

    from .capture.frame import Frame
    from .capture.input import formation_click as click
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.formation import (
        Member,
        TeamState,
        apply_formation,
        desired_order,
        on_formation,
        parse_counter,
        parse_team,
        read_counter,
        should_reform,
    )
    from .flow.screens import load_book, read_texts
    from .tools.windows_ocr import OcrUnavailable

    book = load_book(Path(args.root))
    retry = retry_window is not None
    screen = "2编队/1" if retry else args.screen
    spec = book.spec(screen)
    region_boxes: dict[str, tuple[int, int, int, int]] = {}
    for sidecar in (Path(args.root) / screen).glob("*.roi.json"):
        roi_data = json.loads(sidecar.read_text(encoding="utf-8"))
        for region in roi_data.get("regions", []):
            b = region.get("bbox")
            if b and len(b) == 4:
                region_boxes[str(region["name"])] = (int(b[0]), int(b[1]), int(b[2]), int(b[3]))
        break

    text_spec = replace(spec, texts=[field for field in spec.texts if field.name != "sign_ocr_4"])

    def read_all(frame: Any) -> dict[str, str]:
        try:
            texts = read_texts(text_spec, frame)
        except OcrUnavailable as exc:
            _emit(f"OCR 不可用: {exc}")
            return {}
        compact = {k: "".join(v.split()) for k, v in texts.items() if k != "sign_ocr_4"}
        _emit("OCR: " + " | ".join(f"{k}={v!r}" for k, v in compact.items()))
        pair = read_counter(_frame_rgb(frame))
        if pair is not None:
            compact["sign_ocr_4"] = f"{pair[0]}/{pair[1]}"
            _emit(f"参战人数（模板） {pair[0]}/{pair[1]}")
        return compact

    def center(frame: Any, name: str) -> tuple[int, int]:
        scale = frame.width / max(1, spec.width)
        bx, by, bw, bh = region_boxes.get(name) or spec.text_boxes().get(name) or (0, 0, 0, 0)
        return (round((bx + bw / 2) * scale), round((by + bh / 2) * scale))

    from .flow.plane_record import default_team_path
    from .run.updates import Update, current, recorded_team

    state_path = Path(args.state)
    run = current() if state_path.resolve() == default_team_path().resolve() and args.image is None else None
    state = recorded_team(run) if run else TeamState()
    if not run and state_path.exists():
        state = TeamState.from_dict(json.loads(state_path.read_text(encoding="utf-8")))
    plane = args.plane or (run.plane if run else state.plane) or 1

    if args.image is not None:
        import cv2

        img = cv2.imdecode(np.fromfile(str(args.image), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            _emit(f"错误: 读不到图片 {args.image}")
            return 1
        h, w = img.shape[:2]
        frame = Frame(width=w, height=h, pixels=cv2.cvtColor(img, cv2.COLOR_BGR2RGB).tobytes())
        compact = read_all(frame)
        ok = on_formation(compact)
        _emit("编队页" if ok else "不是编队页")
        return 0 if ok else 1

    from .flow import defense

    guard = defense.required(run)
    if retry:
        window = retry_window
        for _ in polls(0.6):
            frame = window.grab()
            compact = read_all(frame)
            counter = parse_counter(compact.get("sign_ocr_4", ""))
            if (on_formation(compact) and "开始战斗" in compact.get("sign_ocr_2", "")
                    and counter and 0 < counter[1] <= 12):
                break
        else:
            _emit("重试后未确认编队界面和参战人数，停止")
            return 1
        if counter[0] == counter[1] and not guard:
            _emit("原编队已满员，直接开始战斗")
            click(window, *center(frame, "sign_ocr_2"))
            time.sleep(1.2)
            return 0
    else:
        enable_dpi_awareness()
        try:
            window = Window.find(title=args.window, class_name=args.class_name)
        except WindowNotFound as exc:
            _emit(f"错误: 找不到游戏窗口（{exc}）")
            return 1
        frame = window.grab()
        compact = read_all(frame)
        if not on_formation(compact):
            _emit("错误: 当前不在编队页")
            return 1

    members: list[Member] = parse_team(args.team) if args.team else list(state.members)
    if not members:
        _emit("错误: 没有编入人格（用 --team 或先保存 state）")
        return 1

    need, reasons = should_reform(state, members, plane)
    if guard:
        need = True
        reasons.append("首次设置良秀防御策略")
    _emit(f"重排判定: {'需要' if need else '不需要'} ({'; '.join(reasons) or '无'})")
    if retry and (counter is None or len(members) != counter[1]):
        _emit("原编队未满且记录人数与画面不符，停止")
        return 1
    if run and run.plane != plane:
        _emit("本局层数与编队参数不符，停止")
        return 1
    if not retry and (args.verify_only or (not need and not args.force)):
        order = [m.sinner for m in desired_order(members)]
        _emit(f"目标顺序: {order}")
        return 0

    counter = parse_counter(compact.get("sign_ocr_4", ""))
    if counter is None or (counter[1] >= 10 and counter[0] != counter[1]):
        # 卡面逐张入场时可能短暂显示 2/10。重置前等两帧读数稳定。
        for _ in polls(0.4):
            frame = window.grab()
            observed = read_all(frame)
            if not on_formation(observed):
                continue
            pair = parse_counter(observed.get("sign_ocr_4", ""))
            if pair is not None and pair == counter:
                break
            counter = pair
        else:
            counter = None
    if counter is None:
        _emit("错误: 参战人数数字或斜杠模板未匹配")
        return 1
    _emit(f"当前参战计数: {counter[0]}/{counter[1]}")

    expected = len(members)
    if not retry:
        from .flow.formation import frontline_count

        if counter[1] not in {len(members), min(len(members), frontline_count(plane))}:
            _emit("人数上限与本局记录不符，停止重排")
            return 1
        expected = counter[1]
    ordered_members = desired_order(members)[:expected]
    for attempt in range(3):
        if attempt:
            frame = window.grab()
            compact = read_all(frame)
            counter = parse_counter(compact.get("sign_ocr_4", ""))
            if not on_formation(compact) or not counter or counter[1] != expected:
                _emit("无法确认原编队页面或人数上限，停止重排")
                return 1
            _emit(f"编队未完成，重新编队（{attempt}/2）")
        if counter[0] != 0:
            rx, ry = center(frame, "sign_ocr_1")
            for _ in range(args.reset_attempts):
                _emit(f"点击重置选择 ({rx},{ry})")
                click(window, rx, ry)
                time.sleep(0.6)
                frame = window.grab()
                scale = frame.width / 2560
                # 弹出「要重置编队顺序吗？」→ 点确认（按 2560 基准坐标缩放）
                cx, cy = round(1484 * scale), round(926 * scale)
                _emit(f"点击重置确认 ({cx},{cy})")
                click(window, cx, cy)
                time.sleep(0.9)
                frame = window.grab()
                compact = read_all(frame)
                counter = parse_counter(compact.get("sign_ocr_4", ""))
                if expected >= 10 and counter != (0, expected):
                    # 计数动画滞后时只复读，不立刻再次点击重置和确认。
                    for _ in range(4):
                        time.sleep(0.4)
                        frame = window.grab()
                        counter = read_counter(_frame_rgb(frame))
                        if counter == (0, expected):
                            break
                if counter == (0, expected):
                    _emit("重置完成: 参战人数 0/N")
                    break
            if counter != (0, expected):
                _emit("错误: 重置后计数没有变成 0/?")
                return 1

        from .flow.formation import fill_order

        def current_count() -> tuple[int, int] | None:
            return read_counter(_frame_rgb(window.grab()))

        points = [center(frame, f"card_{m.sinner}") for m in ordered_members]
        if fill_order(points, current_count, lambda x, y: click(window, x, y, managed=True), args.gap, _emit):
            break
    else:
        _emit(f"错误: 编队后计数未达到 {expected}/{expected}")
        return 1

    state = apply_formation(state, members, plane)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    formation_data = state.to_dict()
    if run:
        update = Update(run, "formation")
        update.formation(state.order)
        if not update.commit(_emit):
            return 1
        formation_data["run_id"] = run.run_id
    state_path.write_text(json.dumps(formation_data, ensure_ascii=False, indent=2), encoding="utf-8")
    _emit(f"编队完成并写入 {state_path}")
    _emit("目标顺序: " + str(state.order))

    if guard and not defense.ensure(window, current(), _emit, [m.sinner for m in ordered_members]):
        return 1
    if not retry and args.no_start:
        _emit("(--no-start) 未点击开始战斗")
        return 0
    sx, sy = center(frame, "sign_ocr_2")
    _emit(f"点击开始战斗 ({sx},{sy})")
    click(window, sx, sy)
    time.sleep(1.2)
    _emit("已点击开始战斗")
    return 0


def cmd_route_plan(args: argparse.Namespace) -> int:
    from .flow.route import State, choose_balanced, choose_full, parse_scan

    data = json.loads(args.graph.read_text(encoding="utf-8"))
    graph, current = parse_scan(data)
    hud = data.get("hud") or {}
    dice = str(hud.get("dice"))
    roll = args.roll if args.roll is not None else (int(dice) if dice in ("1", "2", "3") else 3)
    throws = args.throws if args.throws is not None else hud.get("throws")
    if throws is None:
        throws = 5
    elif args.throws is None and dice in ("1", "2", "3"):
        throws = max(0, throws) + 1  # 与实机一样，HUD 已扣除当前骰子。
    extra = args.extra if args.extra is not None else hud.get("extra") or 0
    _emit(f"规划参数 骰子 {roll}，剩余 {throws}，额外 {extra}")
    if args.current is not None:
        current = args.current
    if current is None:
        _emit("错误: JSON 里没有 current，请加 --current")
        return 1
    overrides: dict[int, str] = {}
    for item in args.kinds.split(",") if args.kinds else []:
        if not item:
            continue
        index, kind = item.split("=")
        overrides[int(index)] = kind
    for index, kind in overrides.items():
        graph.kinds[index] = kind
    state = State(
        graph=graph,
        current=current,
        throws_left=throws,
        extra_throws=extra,
        slack=args.slack,
    )
    _emit(f"图：{len(graph.kinds)} 节点，当前位置 {current}，首领 {graph.boss}")
    for name, fn in (("full", choose_full), ("balanced", choose_balanced)):
        base = State(
            graph=graph,
            current=current,
            visited=set(),
            throws_left=throws,
            extra_throws=extra,
            slack=args.slack,
        )
        node = fn(base, roll)
        if node is None:
            _emit(f"  {name:8s} → 无可走节点")
        else:
            _emit(f"  {name:8s} → 选 {node}（{graph.kind(node)}，距离 {graph.distance_map(current).get(node)}）")
    strategy = args.strategy
    if strategy is None and args.plane is not None:
        strategy = "full" if args.plane <= 3 else "balanced"
    if strategy:
        fn = choose_full if strategy == "full" else choose_balanced
        plan: list[int] = []
        for _ in range(6):
            node = fn(state, roll)
            if node is None:
                break
            plan.append(node)
            state.advance(node)
            if node == graph.boss:
                break
        _emit(f"  {strategy} 连走：{plan}")
    return 0


def cmd_flow_entry(args: argparse.Namespace) -> int:
    """入口页：排除返回箭头后任一项命中 + 按钮文字（进入/继续/重新开始）。"""

    from .capture.frame import image_from_file
    from .flow.entry import UNFINISHED_MESSAGE, wait_entry_button
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    if args.image is not None:
        frame = image_from_file(args.image)

        def grab() -> tuple[object, int]:
            return _frame_rgb(frame), frame.width
    else:
        from .capture.windows import Window, enable_dpi_awareness

        enable_dpi_awareness()
        window = Window.find(title=args.window, class_name=args.class_name)

        def grab() -> tuple[object, int]:
            current = window.grab()
            return _frame_rgb(current), current.width

    rule = book.rule(args.step) if hasattr(book, "rule") else None
    attempts = max(1, getattr(rule, "attempts", 120) if rule else 120)
    from .flow.entry import read_entry_button

    rgb, width = grab()
    reading = read_entry_button(rgb, width=width)  # type: ignore[arg-type]
    log(f"单帧：{reading.describe()}")
    if args.single:
        if reading.restart:
            _emit(UNFINISHED_MESSAGE)
            return 2
        return 0 if reading.allowed else 1
    result = wait_entry_button(grab, attempts=attempts, interval=0.5, log=log)  # type: ignore[arg-type]
    if result.restart:
        _emit(UNFINISHED_MESSAGE)
        return 2
    return 0 if result.allowed else 1


def cmd_flow_numbers(args: argparse.Namespace) -> int:
    import numpy as np

    from .flow.digits import read_number
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    if args.image is not None:
        from .capture.frame import image_from_file

        frame = image_from_file(args.image)
        match = book.match(frame, threshold=0.55, ocr=True)
        if match is None:
            _emit("未匹配到已登记的流程画面")
            return 1
        spec = match.spec
        _emit(f"画面：{spec.key}")
        if frame.pixels is None:
            _emit("截图无像素")
            return 1
        scale = frame.width / max(1, spec.width)
        rgb = np.frombuffer(frame.pixels, np.uint8).reshape(frame.height, frame.width, 3)
        for text in spec.texts:
            if text.name not in ("sign_ocr4", "sign_ocr5"):
                continue
            x, y, w, h = (round(v * scale) for v in text.box)
            value = read_number(rgb[y : y + h, x : x + w])
            _emit(f"  {text.name}: {value.describe()}（分数 {value.first_score:.2f}/{value.second_score:.2f}）")
        return 0
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import ScenarioActions

    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1
    actions = ScenarioActions(book, window, args.scenario, ocr=True, log=_emit)
    frame, result = actions.locate(args.step)
    _emit(f"画面：{result.screen}（{result.hits}/{result.checks} 项）")
    numbers = actions.read_numbers(frame, args.step)
    for name in ("sign_ocr4", "sign_ocr5"):
        value = numbers[name]
        _emit(f"  {name}: {value.describe()}（分数 {value.first_score:.2f}/{value.second_score:.2f}）")
    return 0


def cmd_flow_signer(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import ScenarioActions
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1
    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    actions = ScenarioActions(book, window, args.scenario, ocr=True, log=log)
    expected, got = actions.switch_sinner(args.step, args.index)
    if args.dry_run:
        _emit(f"dry-run：应点击 sinner_sign_{args.index}，期望 {expected}")
        return 0
    ok = got and expected in got.replace(" ", "")
    _emit(f"罪人 {args.index}：期望 {expected}，OCR {got!r} -> {'成功' if ok else '失败'}")
    return 0 if ok else 2


def cmd_flow_start(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import run_start
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    return run_start(
        book,
        window,
        args.scenario,
        ocr=not args.no_ocr,
        log=log,
        dry_run=args.dry_run,
        max_weekly_xp=args.max_weekly_xp,
    )


def _default_rule(key: str) -> Any:
    from .flow.runner import StepRule

    return StepRule(key=key)


def cmd_flow_auto(args: argparse.Namespace) -> int:
    from .capture.windows import Window, WindowNotFound, enable_dpi_awareness
    from .flow.actions import run_start, run_steps
    from .flow.screens import FlowError, load_book

    try:
        book = load_book(args.root)
    except FlowError as exc:
        _emit(f"错误: {exc}")
        return 1
    enable_dpi_awareness()
    try:
        window = Window.find(title=args.window, class_name=args.class_name)
    except (WindowNotFound, Exception) as exc:
        _emit(f"错误: 找不到游戏窗口（{exc}）")
        return 1

    def log(msg: str) -> None:
        _emit(f"[{time.strftime('%H:%M:%S')}] {msg}")

    if not args.no_start:
        log("入口流程：通行证 → 返回 → 进入")
        code = run_start(
            book,
            window,
            args.scenario,
            ocr=not args.no_ocr,
            log=log,
            dry_run=args.dry_run,
            max_weekly_xp=args.max_weekly_xp,
        )
        if code != 0:
            log(f"入口流程返回 {code}，停止")
            return code
    steps = [part.strip() for part in args.steps.split(",") if part.strip()]
    if not steps:
        log("没有要执行的步骤")
        return 1
    return run_steps(
        book,
        window,
        args.scenario,
        steps,
        ocr=not args.no_ocr,
        log=log,
        dry_run=args.dry_run,
    )


def cmd_layout(args: argparse.Namespace) -> int:
    from .tools.layouts import (
        LayoutError,
        classify_screen,
        composition,
        detect_layouts,
        export_layout,
        find_layouts,
        load_screens,
        register_screen,
        summarize,
    )

    action = args.layout_action
    try:
        if action == "export":
            child_names = {}
            for item in args.child or []:
                if "=" not in item:
                    raise LayoutError(f"--child 需要 old=new 形式：{item}")
                old, new = item.split("=", 1)
                child_names[old.strip()] = new.strip()
            folder = export_layout(
                args.sidecar,
                parent=args.parent,
                name=args.name,
                root=args.root,
                child_names=child_names,
                label=args.label,
                note=args.note,
                overwrite=args.overwrite,
            )
            _emit(f"已导出布局：{folder}")
            return 0
        if action == "detect":
            detections = detect_layouts(
                args.image,
                args.root,
                threshold=args.threshold,
                min_child_score=args.min_child_score,
                allow_unknown=args.allow_unknown,
            )
            counts = composition(detections)
            payload = {
                "image": str(args.image),
                "counts": counts,
                "screen": (classify_screen(args.root, counts) or [None])[0],
                "layouts": [item.to_dict() for item in detections],
            }
            _emit(summarize(counts, root=args.root))
            _emit(json.dumps(payload, ensure_ascii=False, indent=2))
            if args.json is not None:
                args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")
            return 0
        if action == "register":
            counts = {}
            for item in args.counts or []:
                if "=" not in item:
                    raise LayoutError(f"--counts 需要 layout=n 形式：{item}")
                key, value = item.split("=", 1)
                counts[key.strip()] = int(value)
            register_screen(
                args.root,
                name=args.name,
                label=args.label,
                counts=counts,
                source=args.source,
                overwrite=args.overwrite,
            )
            _emit(f"已登记排布：{args.name} {counts}")
            return 0
        if action == "screens":
            data = load_screens(args.root)
            _emit(json.dumps(data, ensure_ascii=False, indent=2))
            return 0
        if action == "list":
            for folder in find_layouts(args.root):
                _emit(folder.name)
            return 0
    except LayoutError as exc:
        _emit(f"错误: {exc}")
        return 1
    raise LayoutError(f"unknown layout action: {action}")


def cmd_app(args: argparse.Namespace) -> int:
    from .tools.app_gui import main as app_main

    return app_main(
        [
            "--config",
            str(args.config),
            "--root",
            str(args.root),
            "--window",
            args.window,
            "--class-name",
            args.class_name,
        ]
    )


def cmd_shotgui(args: argparse.Namespace) -> int:
    from .tools.shot_gui import main as shot_main

    return shot_main(list(args.gui_args))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="schemacraft",
        description="边狱巴士·图式构筑：寻路内核 + 窗口截图/录制/ROI 工具",
    )
    parser.add_argument("--version", action="version", version=f"schemacraft-assistant {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)


    p_win = sub.add_parser("windows", help="列出可见窗口（查找游戏窗口用）")
    p_win.add_argument("--min-client", type=int, default=200, help="最小客户区宽度过滤")
    p_win.set_defaults(func=cmd_windows)

    p_shot = sub.add_parser("shot", help="只截取游戏窗口（窗口级，不受副屏影响）")
    p_shot.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    p_shot.add_argument("--class-name", default=None, help="窗口类名，默认 UnityWndClass")
    p_shot.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    p_shot.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    p_shot.add_argument("--out", type=Path, default=None, help="PNG 输出路径")
    p_shot.add_argument("--canonical", action="store_true", help="尺寸不符时缩放到 2560x1440")
    p_shot.add_argument("--strict", action="store_true", help="尺寸不是 2560x1440 时返回码 2")
    p_shot.set_defaults(func=cmd_shot)

    p_rec = sub.add_parser("record", help="只录制游戏窗口（替代 N 卡回放）")
    p_rec.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    p_rec.add_argument("--class-name", default=None, help="窗口类名，默认 UnityWndClass")
    p_rec.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    p_rec.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    p_rec.add_argument("--fps", type=float, default=20.0, help="目标帧率（PrintWindow 实测约 25ms/帧）")
    p_rec.add_argument("--duration", type=float, default=None, help="录制秒数（连续录制）")
    p_rec.add_argument("--last", type=float, default=None, help="只保留最后 N 秒（即时回放）")
    p_rec.add_argument("--out", type=Path, default=None, help="输出文件，默认 captures/clip_*.mp4")
    p_rec.add_argument("--region", default=None, help="裁剪区域 l,t,r,b")
    p_rec.add_argument("--quality", type=int, default=85, help="环形缓冲的 JPEG 质量（1-100）")
    p_rec.set_defaults(func=cmd_record)

    p_launch = sub.add_parser("launchers", help="生成双击快捷方式（.cmd）到工具目录")
    p_launch.add_argument("--dir", default="userdata/tools", help="输出目录")
    p_launch.add_argument("--python", default=None, help="指定 python.exe 路径（默认自动探测）")
    p_launch.set_defaults(func=cmd_launchers)

    p_perc = sub.add_parser("perceive", help="从截图重建地图点状图（需要 vision 依赖）")
    p_perc.add_argument("--image", action="append", default=None, help="截图路径，可多次给出表示拼接")
    p_perc.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    p_perc.add_argument("--class-name", default=None, help="窗口类名，默认 UnityWndClass")
    p_perc.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    p_perc.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    p_perc.add_argument("--current-template", default=None, help="当前位置灯笼模板 PNG")
    p_perc.add_argument("--icons", default=None, help="图标模板目录（<type>.png）")
    p_perc.add_argument("--frames", type=int, default=1, help="连拍张数，用于拼接屏幕外地图")
    p_perc.add_argument("--burst", type=int, default=1, help="每个视图连拍几帧（图标闪烁，建议 4-6）")
    p_perc.add_argument("--interval", type=float, default=0.12, help="连拍间隔秒（闪烁周期约 0.5s）")
    p_perc.add_argument("--pan-x", type=float, default=0.0, help="每张之间向右显示的地图像素")
    p_perc.add_argument("--pan-y", type=float, default=0.0, help="每张之间向下显示的地图像素")
    p_perc.add_argument("--roll", type=int, default=None, help="骰子点数（仅用于标题）")
    p_perc.add_argument("--moves-left", type=int, default=None, help="剩余投掷次数（仅用于标题）")
    p_perc.add_argument("--title", default="", help="标题行")
    p_perc.add_argument("--cjk", action="store_true", help="用中文标记节点")
    p_perc.add_argument("--ascii", action="store_true", help="用 ASCII 连线（GBK 终端）")
    p_perc.add_argument("--hud", action="store_true", help="顺带读取骰子点数/剩余投掷（需要 vision）")
    p_perc.add_argument(
        "--dark",
        action="store_true",
        help="同时识别灰色未到达节点与已通过节点（需要菱形/图标模板）",
    )
    p_perc.add_argument(
        "--dark-templates",
        default=None,
        help="灰/已通过节点的图标模板目录（默认沿用 --icons）",
    )
    p_perc.add_argument("--state", default=None, help="路线记忆文件（JSON）；多次投掷累积节点与连线")
    p_perc.add_argument("--reset-state", action="store_true", help="忽略已有记忆，从这次扫描重新开始")
    p_perc.add_argument("--plane", type=int, default=None, help="位面编号，记入路线记忆")
    p_perc.add_argument(
        "--connected-only",
        action="store_true",
        help="只记录与当前位置连通的节点（刚进位面时可避开上一图式的残留画框）",
    )
    p_perc.add_argument(
        "--auto-pan",
        action="store_true",
        help="检测到底部/顶部节点被 HUD 遮挡时，自动平移一次后重扫",
    )
    p_perc.add_argument("--json", action="store_true", help="同时输出 JSON")
    p_perc.set_defaults(func=cmd_perceive)

    p_hud = sub.add_parser("hud", help="识别右下角 HUD 的骰子点数与剩余投掷次数")
    p_hud.add_argument("--image", default=None, help="用截图识别（否则截游戏窗口）")
    p_hud.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    p_hud.add_argument("--class-name", default=None, help="窗口类名，默认 UnityWndClass")
    p_hud.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    p_hud.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    p_hud.add_argument("--templates", default=None, help="自定义 HUD 数字模板目录（0-9.png、q.png）")
    p_hud.add_argument("--json", action="store_true", help="输出 JSON")
    p_hud.set_defaults(func=cmd_hud)

    p_reward = sub.add_parser("reward", help="读奖励卡包选择画面（5 张人格 + 2 张 E.G.O. 候选）")
    p_reward.add_argument("--image", default=None, help="用截图识别（否则截游戏窗口）")
    p_reward.add_argument("--window", default=None, help="窗口标题，默认 LimbusCompany")
    p_reward.add_argument("--class-name", default=None, help="窗口类名，默认 UnityWndClass")
    p_reward.add_argument("--exe", default=None, help="进程名，如 LimbusCompany.exe")
    p_reward.add_argument("--backend", default="auto", choices=("auto", "print", "desktop"))
    p_reward.add_argument("--lcwa", default=None, help="LCWA 目录（默认读环境变量 SCHEMACRAFT_LCWA 或 D:\\\\LCWA）")
    p_reward.add_argument("--json", action="store_true", help="输出 JSON")
    p_reward.set_defaults(func=cmd_reward)

    p_run = sub.add_parser("run", help="一局编队状态：图式、人格、E.G.O.、残片")
    run_sub = p_run.add_subparsers(dest="run_action", required=True)
    run_file = {"--run": (None, "状态文件路径，默认 userdata/runs/current.json")}

    recover = run_sub.add_parser("recover", help="仅在人工核实游戏结果后处理待确认的预写")
    recover.add_argument("--result", required=True, choices=("applied", "missed"))
    recover.set_defaults(func=cmd_run)

    p_run_new = run_sub.add_parser("new", help="新建一局状态文件")
    p_run_new.add_argument("--plane", type=int, default=1)
    p_run_new.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_new.set_defaults(func=cmd_run)

    p_run_show = run_sub.add_parser("show", help="打印当前一局")
    p_run_show.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_show.add_argument("--json", action="store_true")
    p_run_show.set_defaults(func=cmd_run)

    p_run_plane = run_sub.add_parser("plane", help="进入下一个图式（校验上限）")
    p_run_plane.add_argument("--plane", type=int, required=True)
    p_run_plane.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_plane.set_defaults(func=cmd_run)

    p_run_enrol = run_sub.add_parser("enroll", help="给某个罪人编入人格")
    p_run_enrol.add_argument("--sinner", required=True, help="01..12")
    p_run_enrol.add_argument("--identity", required=True)
    p_run_enrol.add_argument("--id", dest="identity_id", default=None)
    p_run_enrol.add_argument("--sync", type=int, default=1)
    p_run_enrol.add_argument("--cost", type=int, default=None, help="0..6，未知留空")
    p_run_enrol.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_enrol.set_defaults(func=cmd_run)

    p_run_cost = run_sub.add_parser("cost", help="设置/清空当前人格的 cost")
    p_run_cost.add_argument("--sinner", required=True)
    p_run_cost.add_argument("--cost", type=int, default=None, help="0..6，不填=未知")
    p_run_cost.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_cost.set_defaults(func=cmd_run)

    p_run_drop = run_sub.add_parser("drop", help="删除某个罪人的人格（替换用 enroll 即可）")
    p_run_drop.add_argument("--sinner", required=True)
    p_run_drop.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_drop.set_defaults(func=cmd_run)

    p_run_shard = run_sub.add_parser("shard", help="加残片并自动升同步，IV 级后不再累计")
    p_run_shard.add_argument("--sinner", required=True)
    p_run_shard.add_argument("--add", type=int, required=True)
    p_run_shard.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_shard.set_defaults(func=cmd_run)

    p_run_promote = run_sub.add_parser("promote", help="消耗残片升同步")
    p_run_promote.add_argument("--sinner", required=True)
    p_run_promote.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_promote.set_defaults(func=cmd_run)

    p_run_ego = run_sub.add_parser("ego", help="设置某个罪人的 E.G.O. 槽")
    p_run_ego.add_argument("--sinner", required=True)
    p_run_ego.add_argument("--slot", type=int, required=True, help="1..4")
    p_run_ego.add_argument("--name", required=True)
    p_run_ego.add_argument("--rarity", required=True, choices=("zayin", "teth", "he", "waw"))
    p_run_ego.add_argument("--level", type=int, default=1)
    p_run_ego.add_argument("--run", default=None, help=run_file["--run"][1])
    p_run_ego.set_defaults(func=cmd_run)

    p_select = sub.add_parser("select-sim", help="模拟选人：从必须的卡到补满编队，并写 session JSON")
    p_select.add_argument(
        "--team",
        default="03,02,05,10",
        help="队伍罪人编号，逗号分隔（默认堂吉诃德/浮士德/默尔索/辛克莱）",
    )
    p_select.add_argument("--required", default="03:高级定制::黑派 品牌经理", help="必须的卡「罪人编号:人格名」")
    p_select.add_argument("--budget", type=int, default=6)
    p_select.add_argument("--capacity", type=int, default=4)
    p_select.add_argument("--scenario", default="入口+初始")
    p_select.add_argument("--plane", type=int, default=1)
    p_select.add_argument("--run-id", default=None)
    p_select.add_argument(
        "--out",
        type=Path,
        default=None,
        help="session JSON 路径，默认 userdata/runs/selection_<run_id>.json",
    )
    p_select.add_argument("--json", action="store_true")
    p_select.set_defaults(func=cmd_select_sim)

    p_selrun = sub.add_parser("select-run", help="实机选人：清空→切罪人→找卡→点卡→校验")
    p_selrun.add_argument("--root", type=Path, required=True)
    p_selrun.add_argument("--scenario", default="入口+初始")
    p_selrun.add_argument("--step", default="4_1")
    p_selrun.add_argument("--team", default="03,02,05,10")
    p_selrun.add_argument("--required", default="", help="必须拿下的卡，格式 03:人格名；留空则按队伍顺序自动挑")
    p_selrun.add_argument("--priority", default="", help="优先拿下的卡（不改变槽位顺序），格式 03:人格名")
    p_selrun.add_argument("--budget", type=int, default=6)
    p_selrun.add_argument("--capacity", type=int, default=4)
    p_selrun.add_argument("--window", default="LimbusCompany")
    p_selrun.add_argument("--class-name", default=None)
    p_selrun.add_argument("--plane", type=int, default=1)
    p_selrun.add_argument("--run-id", default=None)
    p_selrun.add_argument("--out", type=Path, default=None)
    p_selrun.add_argument("--dry-run", action="store_true")
    p_selrun.add_argument("--enter", action="store_true", help="选满 4/4 后点「构筑开始」进入")
    p_selrun.set_defaults(func=cmd_select_run)

    p_boss = sub.add_parser("flow-boss", help="无蓝格：环扫首领→点击→头目遭遇战确认")
    p_boss.add_argument("--root", type=Path, default=paths.scenario_root() / Path("地图相关/页面"))
    p_boss.add_argument("--scenario", default="无蓝格首领判断")
    p_boss.add_argument("--screen", default="无蓝格首领判断/shot_001")
    p_boss.add_argument("--window", default="LimbusCompany")
    p_boss.add_argument("--class-name", default="UnityWndClass")
    p_boss.add_argument("--image", type=Path, default=None, help="离线测试：验证这张图是不是头目遭遇战页")
    p_boss.add_argument("--plane", type=int, choices=range(1, 7), help="默认从本局记录读取图式")
    p_boss.add_argument("--attempts", type=int, default=100)
    p_boss.add_argument("--save", type=Path, default=None)
    p_boss.set_defaults(func=cmd_flow_boss)

    p_enter = sub.add_parser("flow-enter", help="点地图节点→进入表象→点击进入")
    p_enter.add_argument("--root", type=Path, default=paths.scenario_root() / Path("战斗流程"))
    p_enter.add_argument("--screen", default="1进入界面/1")
    p_enter.add_argument("--window", default="LimbusCompany")
    p_enter.add_argument("--class-name", default="UnityWndClass")
    p_enter.add_argument("--image", type=Path, default=None)
    p_enter.add_argument("--node", type=int, nargs=2, default=None, metavar=("X", "Y"))
    p_enter.add_argument("--attempts", type=int, default=100)
    p_enter.add_argument("--save", type=Path, default=None)
    p_enter.add_argument("--plane", type=int, choices=range(1, 6))
    p_enter.add_argument("--kind", default="",
                         choices=("battle", "elite", "boss", "event", "special", "temptation", "rest"))
    for entry_parser in (p_enter, p_boss):
        entry_parser.add_argument("--enter-only", action="store_true", help="只执行原入口步骤，不接管节点内部流程")
    p_enter.set_defaults(func=cmd_flow_enter)

    p_report = sub.add_parser("flow-report", help="战斗报告页：通过后确认，失败时重新编队或进入最终结算")
    p_report.add_argument("--root", type=Path, default=paths.scenario_root() / Path("战斗流程"))
    p_report.add_argument("--screen", default="3战斗报告/1")
    p_report.add_argument("--window", default="LimbusCompany")
    p_report.add_argument("--class-name", default="UnityWndClass")
    p_report.add_argument("--image", type=Path, default=None)
    p_report.add_argument("--timeout", type=float, default=300.0)
    p_report.add_argument("--interval", type=float, default=3.0)
    p_report.add_argument("--no-click", action="store_true")
    p_report.set_defaults(func=cmd_flow_report)

    p_reward_flow = sub.add_parser(
        "flow-reward", help="奖励选择页（拆包后）：读人格/EGO 卡、确定蓝态；--probe 点击读所选项目验证罪人"
    )
    p_reward_flow.add_argument("--image", type=Path, default=None)
    p_reward_flow.add_argument(
        "--layout",
        choices=("auto", "boss", "1sinner1ego", "1sinner2ego", "2ego", "2sinner", "2sinner1ego", "3sinner"),
        default="auto",
    )
    p_reward_flow.add_argument("--window", default="LimbusCompany")
    p_reward_flow.add_argument("--class-name", default="UnityWndClass")
    p_reward_flow.add_argument("--json", type=Path, default=None)
    p_reward_flow.add_argument("--save", type=Path, default=None)
    p_reward_flow.add_argument(
        "--probe",
        action="append",
        default=[],
        help="实测点击探测：identity:N / ego:N（点一次读所选项目，再点一次取消）",
    )
    p_reward_flow.add_argument("--boss-reward", action="store_true", help="当前为首领战后卡包")
    p_reward_flow.add_argument("--apply", action="store_true", help="按卡包决策先写入再点击领取")
    p_reward_flow.set_defaults(func=cmd_flow_reward)

    p_elite = sub.add_parser(
        "flow-elite", help="精锐奖励选择页：读替换/编入卡→按权重决策 替换/编入/成长/拒绝；--apply 点击选项并确认"
    )
    p_elite.add_argument("--image", type=Path, default=None)
    p_elite.add_argument("--window", default="LimbusCompany")
    p_elite.add_argument("--class-name", default="UnityWndClass")
    p_elite.add_argument("--json", type=Path, default=None)
    p_elite.add_argument("--save", type=Path, default=None)
    p_elite.add_argument("--strategy", default="", help="策略名（默认取 app_config.json 的 strategy，缺省 default）")
    p_elite.add_argument("--weights", type=Path, default=None, help="直接指定权重 JSON")
    p_elite.add_argument("--team", default="", help="当前编队人格 id 列表，逗号分隔")
    p_elite.add_argument("--capacity", type=int, default=None, help="编入上限（默认不限制）")
    p_elite.add_argument("--team-levels", default="", help="当前编队各人格同步等级，如 10207:1,10204:3")
    p_elite.add_argument("--team-costs", default="", help="当前编队各人格实战卡面 cost，如 10209:5")
    p_elite.add_argument(
        "--enlist-old-level", type=int, default=None, help="离线：编入替换弹窗里旧人格的同步等级(1-4)"
    )
    p_elite.add_argument(
        "--enlist-new-level", type=int, default=None, help="离线：编入替换弹窗里新人格的同步等级(1-4)"
    )
    p_elite.add_argument("--apply", action="store_true", help="实机点击选项并确认（替换详情页后续处理）")
    p_elite.set_defaults(func=cmd_flow_elite)

    p_settlement = sub.add_parser("flow-settlement", help="判定构筑成败、确认经验结算并返回首页")
    p_settlement.set_defaults(func=cmd_flow_settlement)
    p_event = sub.add_parser("flow-event", help="上拖事件栏，选择末项拒绝或头目无变化并确认")
    p_event.add_argument("--event-kind", choices=("event", "special"), default="")
    p_event.set_defaults(func=cmd_flow_event)
    p_temptation = sub.add_parser("flow-temptation", help="诱惑页：仅比较免费替换与拒绝")
    p_temptation.set_defaults(func=cmd_flow_event, temptation_only=True)

    p_rest = sub.add_parser("flow-rest", help="第1–5层休整，第5层先兑换并使用泛用残片")
    p_rest.add_argument("--plane", type=int, required=True, help="当前图式（1~5）")
    p_rest.set_defaults(func=cmd_flow_clearance, rest_only=True)

    p_clear = sub.add_parser(
        "flow-clearance",
        help="图式通关奖励页：第1/4图式选card_2，第2/3图式选card_1 → 点确认进入下一页",
    )
    p_clear.add_argument("--plane", type=int, required=True, help="当前图式（1~4）")
    p_clear.add_argument(
        "--priority-sinner", type=lambda v: str(v).zfill(2), choices=[f"{i:02d}" for i in range(1, 13)],
        help="覆盖首领成长的优先罪人编号，休整成长忽略此参数",
    )
    for flow_parser in (p_clear, p_rest, p_event, p_temptation, p_settlement):
        flow_parser.add_argument("--image", type=Path, default=None)
        flow_parser.add_argument("--window", default="LimbusCompany")
        flow_parser.add_argument("--class-name", default="UnityWndClass")
        flow_parser.add_argument("--json", type=Path, default=None)
        flow_parser.add_argument("--save", type=Path, default=None)
        flow_parser.add_argument("--apply", action="store_true", help="执行实机操作")
    p_clear.add_argument("--force", action="store_true", help="即使页面判定失败也继续")
    p_clear.set_defaults(func=cmd_flow_clearance)

    p_pack = sub.add_parser("flow-pack", help="卡包选择页：读前后排→刷新策略→选包→拆开")
    p_pack.add_argument("--root", type=Path, default=paths.scenario_root() / Path("奖励获取相关/卡包内容"))
    p_pack.add_argument("--screen", default="卡包选择/1")
    p_pack.add_argument("--window", default="LimbusCompany")
    p_pack.add_argument("--class-name", default="UnityWndClass")
    p_pack.add_argument("--image", type=Path, default=None)
    p_pack.add_argument("--boss-reward", action="store_true", help="当前为首领战后卡包")
    p_pack.add_argument("--plane", type=int, default=0, help="当前图式，默认读取本局记录")
    p_pack.add_argument("--dry-run", action="store_true")
    p_pack.add_argument("--max-refresh", type=int, default=3)
    p_pack.add_argument("--force", action="store_true")
    p_pack.add_argument("--save", type=Path, default=None)
    p_pack.set_defaults(func=cmd_flow_pack)

    p_form = sub.add_parser("flow-form", help="编队页：重置→按权重点卡→核对→开始战斗")
    p_form.add_argument("--root", type=Path, default=paths.scenario_root() / Path("战斗流程"))
    p_form.add_argument("--screen", default="2编队/1")
    p_form.add_argument("--window", default="LimbusCompany")
    p_form.add_argument("--class-name", default="UnityWndClass")
    p_form.add_argument("--image", type=Path, default=None)
    from .flow.plane_record import default_team_path

    for team_parser in (p_report, p_form):
        team_parser.add_argument("--team", default="", help="sinner:cost,sinner:cost,...")
        team_parser.add_argument("--plane", type=int, default=0)
        team_parser.add_argument("--state", default=str(default_team_path()))
        team_parser.add_argument("--reset-attempts", type=int, default=6)
        team_parser.add_argument("--gap", type=float, default=0.4)
    p_form.add_argument("--no-start", action="store_true")
    p_form.add_argument("--verify-only", action="store_true")
    p_form.add_argument("--force", action="store_true")
    p_form.set_defaults(func=cmd_flow_form)

    p_mapscan = sub.add_parser("flow-mapscan", help="寻路界面（最小缩放）：蓝格/红提示/首领/连线")
    p_mapscan.add_argument("--image", type=Path, default=None)
    p_mapscan.add_argument("--window", default="LimbusCompany")
    p_mapscan.add_argument("--class-name", default=None)
    p_mapscan.add_argument("--json", type=Path, default=None)
    p_mapscan.add_argument("--save", type=Path, default=None, help="保存标注后的 PNG")
    p_mapscan.add_argument("--view", type=Path, action="append", default=[], help="第五层同一位置连续平移地图截图")
    p_mapscan.add_argument("--roll", type=int, default=None, help="骰子点数：计算可达节点")
    p_mapscan.add_argument(
        "--current",
        type=lambda value: tuple(int(part) for part in value.split(",")),
        default=None,
        help="当前位置像素坐标 x,y（默认用模板找）",
    )
    p_mapscan.set_defaults(func=cmd_flow_mapscan)

    p_plane5 = sub.add_parser("flow-plane5", help="第5图式：投骰后测首领格相对当前格的网格偏移（仅记录一次）")
    p_plane5.add_argument("--image", type=Path, default=None)
    p_plane5.add_argument("--window", default="LimbusCompany")
    p_plane5.add_argument("--class-name", default=None)
    p_plane5.add_argument("--state", type=Path, default=None, help="记录文件（默认 userdata/runs/plane5_hint.json）")
    p_plane5.add_argument("--view", type=Path, action="append", default=[], help="同位置同缩放的连续平移截图，可重复")
    p_plane5.add_argument("--step", type=float, default=None, help="格距像素（默认用扫描/197px）")
    p_plane5.add_argument("--roll", action="store_true", help="先点击骰子(2140,1120)投掷一次再测")
    p_plane5.add_argument("--force", action="store_true", help="覆盖已有第5层记录")
    p_plane5.set_defaults(func=cmd_flow_plane5)

    p_route = sub.add_parser("route-plan", help="用地图 JSON 演示两套寻路策略")
    p_route.add_argument("--graph", type=Path, required=True, help="flow-mapscan --json 的输出")
    p_route.add_argument("--plane", type=int, choices=range(1, 7), help="前三层默认全清，后续保余量")
    p_route.add_argument("--current", type=int, default=None)
    p_route.add_argument("--roll", type=int, default=None, help="覆盖截图读数，缺失时默认 3")
    p_route.add_argument("--throws", type=int, default=None, help="覆盖截图读数，缺失时默认 5")
    p_route.add_argument("--extra", type=int, default=None, help="覆盖截图读数，缺失时默认 0")
    p_route.add_argument("--slack", type=int, default=0)
    p_route.add_argument("--strategy", choices=("full", "balanced"), default=None)
    p_route.add_argument("--kinds", default="", help='覆盖节点类型，如 "1=elite,4=rest"')
    p_route.set_defaults(func=cmd_route_plan)

    p_entry = sub.add_parser("flow-entry", help="入口页：3中2 判定 + 读按钮（进入/继续/重新开始）")
    p_entry.add_argument("--root", type=Path, required=True)
    p_entry.add_argument("--step", default="1")
    p_entry.add_argument("--image", type=Path, default=None)
    p_entry.add_argument("--window", default="LimbusCompany")
    p_entry.add_argument("--class-name", default=None)
    p_entry.add_argument("--single", action="store_true", help="只读一帧，不重试")
    p_entry.set_defaults(func=cmd_flow_entry)

    p_boot = sub.add_parser("flow-boot", help="一条命令：入口→通行证→进入→编队→选人→构筑开始")
    p_boot.add_argument("--root", type=Path, default=paths.scenario_root())
    p_boot.add_argument("--scenario", default="入口+初始")
    p_boot.add_argument("--team", default="03,02,05,10")
    p_boot.add_argument("--required", default="", help="必须拿下的卡 03:人格名；留空则按 --team 顺序")
    p_boot.add_argument("--priority", default="", help="优先拿下的卡 03:人格名（不改变槽位顺序）")
    p_boot.add_argument("--budget", type=int, default=6)
    p_boot.add_argument("--capacity", type=int, default=4)
    p_boot.add_argument("--window", default="LimbusCompany")
    p_boot.add_argument("--class-name", default=None)
    p_boot.add_argument("--no-ocr", action="store_true")
    p_boot.add_argument("--dry-run", action="store_true")
    p_boot.add_argument("--max-weekly-xp", type=int, default=None)
    p_boot.add_argument("--run-mode", choices=("single", "weekly", "continuous"))
    p_boot.add_argument("--route-mode", choices=("recommended", "custom"), default="recommended")
    p_boot.add_argument("--manual-boss-5", action="store_true")
    p_boot.add_argument("--resolution", default="2560x1440", help="目标画面尺寸，如 2560x1440")
    p_boot.add_argument("--lock-resolution", action="store_true", default=True,
                        help="运行期间持续把游戏客户区锁定到 --resolution")
    p_boot.set_defaults(func=cmd_flow_boot)

    p_flow = sub.add_parser("flow", help="流程画面识别：根据 shots/流程 的标注判定当前画面")
    p_flow.add_argument("--root", type=Path, required=True, help="流程目录（含编号步骤的截图与 roi）")
    p_flow.add_argument("--image", type=Path, default=None, help="离线识别一张截图；不给则截游戏窗口")
    p_flow.add_argument("--window", default="LimbusCompany")
    p_flow.add_argument("--class-name", default=None)
    p_flow.add_argument("--threshold", type=float, default=0.55)
    p_flow.add_argument("--ocr", action="store_true", help="同时读取 sign_ocr_* 的文字")
    p_flow.add_argument("--json", type=Path, default=None)
    p_flow.add_argument("--save", type=Path, default=None, help="未匹配时把当前截图存到这里")
    p_flow.set_defaults(func=cmd_flow)

    p_numbers = sub.add_parser("flow-numbers", help="读选人界面的「剩余经费 X/6」「构筑开始 N/4」")
    p_numbers.add_argument("--root", type=Path, required=True)
    p_numbers.add_argument("--scenario", default="入口+初始")
    p_numbers.add_argument("--step", default="4_1")
    p_numbers.add_argument("--image", type=Path, default=None)
    p_numbers.add_argument("--window", default="LimbusCompany")
    p_numbers.add_argument("--class-name", default=None)
    p_numbers.set_defaults(func=cmd_flow_numbers)

    p_signer = sub.add_parser("flow-signer", help="点 sinner_sign_N 并用 OCR 验证罪名切换")
    p_signer.add_argument("--root", type=Path, required=True)
    p_signer.add_argument("--scenario", default="入口+初始")
    p_signer.add_argument("--step", default="4_1")
    p_signer.add_argument("--index", type=int, required=True, help="1..12")
    p_signer.add_argument("--window", default="LimbusCompany")
    p_signer.add_argument("--class-name", default=None)
    p_signer.add_argument("--dry-run", action="store_true")
    p_signer.set_defaults(func=cmd_flow_signer)

    p_start = sub.add_parser("flow-start", help="入口→通行证→返回→点“进入”的完整入口流程")
    p_start.add_argument("--root", type=Path, required=True)
    p_start.add_argument("--scenario", default="入口+初始")
    p_start.add_argument("--window", default="LimbusCompany")
    p_start.add_argument("--class-name", default=None)
    p_start.add_argument("--max-weekly-xp", type=int, default=None, help="每周经验达到该值就停止")
    p_start.add_argument("--dry-run", action="store_true")
    p_start.add_argument("--no-ocr", action="store_true")
    p_start.set_defaults(func=cmd_flow_start)

    p_auto = sub.add_parser("flow-auto", help="入口流程 + 一串步骤（默认定型编队到选人）")
    p_auto.add_argument("--root", type=Path, required=True)
    p_auto.add_argument("--scenario", default="入口+初始")
    p_auto.add_argument("--steps", default="3_1,3_2,3_3", help="逗号分隔的步骤编号")
    p_auto.add_argument("--window", default="LimbusCompany")
    p_auto.add_argument("--class-name", default=None)
    p_auto.add_argument("--max-weekly-xp", type=int, default=None)
    p_auto.add_argument("--no-start", action="store_true", help="跳过入口流程，从当前画面开始")
    p_auto.add_argument("--dry-run", action="store_true")
    p_auto.add_argument("--no-ocr", action="store_true")
    p_auto.set_defaults(func=cmd_flow_auto)

    p_run = sub.add_parser("flow-run", help="执行一个流程步骤：识别画面→点击→校验下一步")
    p_run.add_argument("--root", type=Path, required=True)
    p_run.add_argument("--scenario", required=True, help="场景文件夹名，如 入口+初始")
    p_run.add_argument("--step", default="1", help="步骤编号（子文件夹名）")
    p_run.add_argument("--window", default="LimbusCompany")
    p_run.add_argument("--class-name", default=None)
    p_run.add_argument("--attempts", type=int, default=10)
    p_run.add_argument("--interval", type=float, default=0.5)
    p_run.add_argument("--wait", type=float, default=0.8, help="点击后等待秒数")
    p_run.add_argument("--dry-run", action="store_true")
    p_run.add_argument("--no-ocr", action="store_true")
    p_run.add_argument("--save-dir", type=Path, default=paths.root() / "userdata" / "flow_runs")
    p_run.set_defaults(func=cmd_flow_run)

    p_layout = sub.add_parser("layout", help="基础卡布局库：导出/检测/登记排布（奖励界面用）")
    layout_sub = p_layout.add_subparsers(dest="layout_action", required=True)
    p_lay_exp = layout_sub.add_parser("export", help="把一个带子框的父框整理进布局库")
    p_lay_exp.add_argument("--sidecar", type=Path, required=True, help="源 ROI JSON（<图片>.roi.json）")
    p_lay_exp.add_argument("--parent", required=True, help="要导出的父框名，如 card_1")
    p_lay_exp.add_argument("--name", required=True, help="新布局名，如 persona_card")
    p_lay_exp.add_argument("--root", type=Path, required=True, help="布局库根目录")
    p_lay_exp.add_argument("--child", action="append", help="子框改名 old=new，可重复")
    p_lay_exp.add_argument("--label", default="", help="中文说明")
    p_lay_exp.add_argument("--note", default="", help="备注")
    p_lay_exp.add_argument("--overwrite", action="store_true")
    p_lay_exp.set_defaults(func=cmd_layout)

    p_lay_det = layout_sub.add_parser("detect", help="对一张截图按布局库识别")
    p_lay_det.add_argument("--image", type=Path, required=True)
    p_lay_det.add_argument("--root", type=Path, required=True)
    p_lay_det.add_argument("--threshold", type=float, default=0.55)
    p_lay_det.add_argument("--min-child-score", type=float, default=0.0)
    p_lay_det.add_argument("--allow-unknown", action="store_true")
    p_lay_det.add_argument("--json", type=Path, default=None)
    p_lay_det.set_defaults(func=cmd_layout)

    p_lay_reg = layout_sub.add_parser("register", help="登记一种排布（如 3p2e）")
    p_lay_reg.add_argument("--root", type=Path, required=True)
    p_lay_reg.add_argument("--name", required=True)
    p_lay_reg.add_argument("--label", default="")
    p_lay_reg.add_argument("--counts", action="append", help="layout=n，可重复")
    p_lay_reg.add_argument("--source", default="")
    p_lay_reg.add_argument("--overwrite", action="store_true")
    p_lay_reg.set_defaults(func=cmd_layout)

    p_lay_screens = layout_sub.add_parser("screens", help="打印已登记的排布")
    p_lay_screens.add_argument("--root", type=Path, required=True)
    p_lay_screens.set_defaults(func=cmd_layout)

    p_lay_list = layout_sub.add_parser("list", help="列出布局库里的布局")
    p_lay_list.add_argument("--root", type=Path, required=True)
    p_lay_list.set_defaults(func=cmd_layout)

    p_app = sub.add_parser("app", help="主界面：设置（初始/优先人格、寻路模式）+ 日志")
    p_app.add_argument("--config", type=Path, default=None, help="配置 JSON（默认 userdata/app_config.json）")
    p_app.add_argument("--root", type=Path, default=None, help="流程场景根目录")
    p_app.add_argument("--window", default="LimbusCompany")
    p_app.add_argument("--class-name", default="UnityWndClass")
    p_app.set_defaults(func=cmd_app)

    p_shotgui = sub.add_parser("shotgui", help="截图台：预览 + 选文件夹 + 按规则自动编号")
    p_shotgui.add_argument("gui_args", nargs=argparse.REMAINDER, help="透传给截图台的参数")
    p_shotgui.set_defaults(func=cmd_shotgui)

    p_roimatch = sub.add_parser("roimatch", help="用 ROI 标注（父框+子框）在图片上做模板匹配")
    p_roimatch.add_argument("--image", type=Path, required=True, help="要匹配的截图")
    p_roimatch.add_argument("--sidecar", type=Path, required=True, help="ROI JSON（<图片>.roi.json）")
    p_roimatch.add_argument("--templates", type=Path, default=None, help="模板目录，默认 JSON 旁的 templates/")
    p_roimatch.add_argument("--threshold", type=float, default=0.75)
    p_roimatch.add_argument(
        "--allow-unknown",
        action="store_true",
        help="保留未能被子模板判定的命中（默认丢弃，避免误报）",
    )
    p_roimatch.add_argument(
        "--min-child-score",
        type=float,
        default=0.0,
        help="子模板最低分（0=不过滤；布局匹配建议 0.9）",
    )
    p_roimatch.add_argument("--json", type=Path, default=None, help="把命中写成 JSON")
    p_roimatch.set_defaults(func=cmd_roimatch)

    p_roi = sub.add_parser("roi", help="打开 ROI 标注器（交互式，需要 Pillow）")
    p_roi.add_argument("roi_args", nargs=argparse.REMAINDER, help="透传给 ROI 工具的参数")
    p_roi.set_defaults(func=cmd_roi)

    p_map = sub.add_parser("map", help="打印一张位面图")
    p_map.add_argument("--seed", type=int, default=42)
    p_map.add_argument("--plane", type=int, default=1)
    p_map.add_argument("--mask", action="store_true", help="蒙版：隐藏所有节点类型")
    p_map.add_argument("--artifacts", type=Path, default=None, help="另存 PNG 的目录")
    p_map.set_defaults(func=cmd_map)

    p_sim = sub.add_parser("simulate", help="用指定策略跑 1..5 个位面")
    p_sim.add_argument("--seed", type=int, default=42)
    p_sim.add_argument("--planes", type=int, default=5)
    p_sim.add_argument("--policy", default="safe", choices=POLICY_NAMES)
    p_sim.add_argument("--fog", default="types", choices=[str(mode) for mode in FogMode])
    p_sim.add_argument("--rolls", default=None, help="固定骰子序列，例如 1,2,3")
    p_sim.add_argument("--replay", action="store_true", help="打印首个位面的逐投掷回放")
    p_sim.add_argument("--replay-plane", type=int, default=1)
    p_sim.add_argument("--verbose", action="store_true", help="打印每个位面的路由表")
    p_sim.add_argument("--json", type=Path, default=None)
    p_sim.add_argument("--artifacts", type=Path, default=None)
    _add_rule_options(p_sim)
    p_sim.set_defaults(func=cmd_simulate)

    p_bench = sub.add_parser("bench", help="批量比较策略")
    p_bench.add_argument("--planes", type=int, default=200)
    p_bench.add_argument("--seed", type=int, default=0)
    p_bench.add_argument("--policies", default=",".join(POLICY_NAMES))
    p_bench.add_argument("--fog", default="types", choices=[str(mode) for mode in FogMode])
    p_bench.add_argument("--json", type=Path, default=None)
    p_bench.add_argument("--artifacts", type=Path, default=None)
    _add_rule_options(p_bench)
    p_bench.set_defaults(func=cmd_bench)

    p_demo = sub.add_parser("demo", help="蒙版视野 + 逐帧决策演示")
    p_demo.add_argument("--seed", type=int, default=42)
    p_demo.add_argument("--plane", type=int, default=1)
    p_demo.add_argument("--policy", default="safe", choices=POLICY_NAMES)
    p_demo.add_argument("--fog", default="types", choices=[str(mode) for mode in FogMode])
    p_demo.add_argument("--rolls", default=None, help="固定骰子序列，例如 1,2,2,1")
    p_demo.add_argument("--artifacts", type=Path, default=None)
    _add_rule_options(p_demo)
    p_demo.set_defaults(func=cmd_demo)

    p_val = sub.add_parser("validate", help="校验 JSON 位面文件")
    p_val.add_argument("--file", type=Path, required=True)
    p_val.set_defaults(func=cmd_validate)

    p_exp = sub.add_parser("export", help="导出随机生成的位面 JSON")
    p_exp.add_argument("--seed", type=int, default=42)
    p_exp.add_argument("--planes", type=int, default=5)
    p_exp.add_argument("--out", type=Path, default=Path("samples/run.json"))
    _add_rule_options(p_exp)
    p_exp.set_defaults(func=cmd_export)
    return parser


def main(argv: Sequence[str] | None = None, *, node_context: argparse.Namespace | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "shotgui":
        from .tools.shot_gui import main as shot_main

        return shot_main(args_list[1:])
    if args_list and args_list[0] == "roi":
        # The ROI tool owns its own flags (`--window`, `--image`, `--check`, ...).
        from .tools.roi_gui import main as roi_main

        return roi_main(args_list[1:])
    parser = build_parser()
    args = parser.parse_args(args_list)
    args.node_context = node_context
    try:
        cmd = args_list[0] if args_list else ""
        live = (cmd in {"flow-boot", "select-run", "flow-auto", "flow-start", "flow-run", "flow-signer",
                        "flow-enter", "flow-boss", "flow-form", "flow-report", "flow-pack"}
                or getattr(args, "apply", False) or (cmd == "flow-reward" and args.probe)
                or (getattr(args, "roll", False) and cmd == "flow-plane5"))
        if live and not any(getattr(args, key, False) for key in ("image", "dry_run", "verify_only", "no_click")):
            def execute() -> int:
                with monitoring(_emit):
                    return int(args.func(args))

            return diagnostics.run(cmd, execute, _emit)
        return int(args.func(args))
    except (GenerationError, PayloadError, MapScanError, ValueError) as exc:
        _emit(f"错误: {exc}")
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

