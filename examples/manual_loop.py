"""最小可用的“机器人主循环”示例：Observati​on → 策略 → 动作。

和 `schemacraft simulate` 里的 `Simulator.run_plane` 不同，这里**手动**驱动每一步，
模拟未来的截图脚本会经历的顺序：

    投掷 → 读屏得到 Observation → 策略选择节点 → 点击 → 重新读屏

`Engine` 在这里扮演“游戏”，`Simulator.observe` 扮演“截图 + 识别”（带蒙版）。
接入真实游戏时，把 ``engine.roll()`` 换成“点投掷按钮”，
把 ``engine.move(choice)`` 换成“点节点坐标”，其余代码不变。

运行：

    PYTHONPATH=src python examples/manual_loop.py --seed 42 --plane 1 --rolls 2,1,1
"""

from __future__ import annotations

import argparse
import json
import random

from schemacraft_assistant import (
    DEFAULT_RULES,
    Engine,
    PlaneGenerator,
    Simulator,
    make_policy,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--plane", type=int, default=1)
    parser.add_argument("--policy", default="safe")
    parser.add_argument("--rolls", default=None, help="钉死骰序，如 2,1,1")
    parser.add_argument("--dump-observations", action="store_true", help="输出每步 Observation JSON")
    args = parser.parse_args()

    plane = PlaneGenerator(seed=args.seed).generate(args.plane)
    rolls = tuple(int(part) for part in args.rolls.split(",")) if args.rolls else None
    engine = Engine(plane, DEFAULT_RULES, rng=random.Random(args.seed), roll_sequence=rolls)
    policy = make_policy(args.policy)
    simulator = Simulator(policy, DEFAULT_RULES)  # 只借用它的 observe()

    print(f"位面 {plane.index}: 起点 {plane.start} / 休息 {plane.rest} / 首领 {plane.boss}"
          f" / 距离 {plane.distance_to_boss} / 投掷预算 {engine.budget}")

    while not engine.cleared:
        roll = engine.roll()
        observation = simulator.observe(engine)
        if args.dump_observations:
            print(json.dumps(observation.to_dict(), ensure_ascii=False))

        choice = policy.choose(observation)
        print(
            f"[投掷 {engine.rolls}] 骰子={roll} 剩余={engine.throws_left}"
            f" 可达={list(observation.candidates())} -> 选择 {choice}"
        )
        if choice is None:
            print("没有可落点：真实脚本应处理动画/弹窗后重试")
            return 1
        try:
            event = engine.move(choice)
        except ValueError as exc:  # IllegalMoveError 是 ValueError 的子类
            print(f"非法移动：{exc}")
            return 1
        print(
            f"  落点 {event.to_node} ({event.node_type.label_zh if event.node_type else '?'})"
            f" 移动 {event.distance} 格，额外投掷 +{event.extra_throw_gained}"
        )

    print(f"通关：投掷 {engine.rolls} / 预算 {engine.budget} / 扭曲 {engine.distortion}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
