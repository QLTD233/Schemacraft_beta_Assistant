from schemacraft_assistant.app.config import AppConfig
from schemacraft_assistant.flow import japanese as ja
from schemacraft_assistant.flow.report import parse_retry
from schemacraft_assistant.flow.rewardpick import parse_selected_text


def test_language_is_opt_in(monkeypatch):
    config = AppConfig.from_dict({"game_language": "日语（未测试）"})
    config.validate()
    assert config.to_dict()["game_language"] == "日语（未测试）"
    assert AppConfig.from_dict({}).game_language == "中文"
    original = (71, 49, 296, 103)
    monkeypatch.delenv("SCHEMACRAFT_LANGUAGE", raising=False)
    assert ja.box(original) == original
    monkeypatch.setenv("SCHEMACRAFT_LANGUAGE", "ja")
    assert ja.box(original) == (60, 45, 425, 105)
    assert ja.box((200, 100, 100, 42)) == (200, 100, 100, 42)


def test_localized_actions_and_retry():
    for jp, expected in [
        ("ホンルを編成", ("enlist", "鸿璐")),
        ("ムルソーの人格を交換", ("replace_persona", "默尔索")),
        ("イサンのE.G.Oを保管", ("save_ego", "李箱")),
        ("ホンルを編成,ドンキホーテのE.G.Oを交換", ("replace_ego", "堂吉诃德")),
    ]:
        assert parse_selected_text(ja.translate(jp)) == expected
    assert parse_retry(ja.translate("再挑戦(残り回数2)")) == 2
    assert parse_retry(ja.translate("再挑戦(残り回数0)")) is None
    assert ja.translate("受け取らない") == "拒绝"
    assert ja.translate("スキーマクリア報酬:囚人パック") == "图式通关奖励:罪人卡包"
    assert ja.translate("スキーマ構築パス") == "图式构筑通行证"
    assert ja.translate("パスレベル上昇") == "通行证等级提升"
    assert not ja.nearest("", ja.data()["人格"], .64)[0]



def test_ja_identity_shards(monkeypatch):
    import numpy as np

    from schemacraft_assistant.flow.rewardpick import read_shard_info

    monkeypatch.setenv("SCHEMACRAFT_LANGUAGE", "ja")
    crop = np.zeros((44, 184, 3), dtype=np.uint8)
    monkeypatch.setattr(ja, "raw", lambda img: "欠片+2" if img.shape[1] == 127 else "欠片+29")
    assert read_shard_info(crop) == (2, False)
    monkeypatch.setattr(ja, "raw", lambda img: "汎用欠片:1")
    assert read_shard_info(crop) == (1, True)
    monkeypatch.setattr(ja, "raw", lambda img: "欠片+29")
    assert read_shard_info(crop) == (None, None)


def test_ja_wrapped_devyat_name(monkeypatch):
    narrow, wider = object(), object()
    monkeypatch.setattr(ja, "raw", lambda line: line)
    for parts in (["北部", "ヂェーヴィチ協会3課"], ["北部ヂェーヴィチ", "協会3課"],
                  ["SEASON", "北部ヂェーヴィチ協会", "3課"]):
        def rows(image, threshold, lines=parts):
            return [(0, 30, line) for line in (lines if image is wider else ["3課"])]

        monkeypatch.setattr(ja, "rows", rows)
        assert ja.card(narrow, ["Девять协会 北部3科"], extended=wider) == "Девять协会 北部3科"


def test_three_line_card_margin_retry(monkeypatch):
    import numpy as np

    from schemacraft_assistant.flow import rewardpick as rp

    monkeypatch.setenv("SCHEMACRAFT_LANGUAGE", "ja")
    img = np.zeros((160, 300, 3), np.uint8)
    for start in (15, 50, 93):
        img[start:start+12, 50:150] = 255
    lines = {15: "北部ヂェ", 50: "ーヴィチ協", 93: "会3課"}
    for i, start in enumerate(lines):
        img[start:start+12, 50:150] = 220+i
    monkeypatch.setattr(ja, "raw", lambda line: list(lines.values())[int(line.max())-220])
    name = "Девять协会 北部3科"
    assert rp.read_card_name(img, (10, 20, 240, 80), lexicon=[name]) == name
