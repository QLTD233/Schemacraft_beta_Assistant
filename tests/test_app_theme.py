"""界面主题默认值、持久化和系统动态配色。"""
from unittest.mock import patch

import pytest

from schemacraft_assistant.app.config import AppConfig, ConfigError, load_config, save_config
from schemacraft_assistant.tools import app_theme


def test_theme_defaults_and_round_trip(tmp_path):
    config = AppConfig.from_dict({"game_language": "日语（未测试）"})
    assert config.theme == "跟随系统"
    for mode in ("浅色", "深色", "跟随系统"):
        updated = AppConfig.from_dict({**config.to_dict(), "theme": mode})
        path = tmp_path / "app_config.json"
        save_config(updated, path)
        assert load_config(path) == updated
    with pytest.raises(ConfigError):
        AppConfig(theme="invalid").validate()


def test_system_and_fixed_theme():
    with patch.object(app_theme, "system_dark", side_effect=[False, True]) as detect:
        assert app_theme.resolve("跟随系统") is app_theme.LIGHT
        assert app_theme.resolve("跟随系统") is app_theme.DARK
        assert app_theme.resolve("浅色") is app_theme.LIGHT
        assert app_theme.resolve("深色") is app_theme.DARK
        assert detect.call_count == 2
