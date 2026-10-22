# 测试：配置回退。超时默认 40 秒，代理留空交给全局。

import unittest

from astrbot_plugin_codex_reset.business.settings import proxy, timeout_seconds


class SettingsTest(unittest.TestCase):
    """超时与代理配置的默认值。"""

    def test_timeout_defaults_to_40(self):
        """没有配置、空配置或非正数时都用 40 秒。"""
        self.assertEqual(timeout_seconds(None), 40)
        self.assertEqual(timeout_seconds({}), 40)
        self.assertEqual(timeout_seconds({"http_timeout_seconds": 0}), 40)
        self.assertEqual(timeout_seconds({"http_timeout_seconds": -5}), 40)

    def test_timeout_keeps_valid_value(self):
        """正数配置原样使用。"""
        self.assertEqual(timeout_seconds({"http_timeout_seconds": 90}), 90)

    def test_proxy_empty_by_default(self):
        """没配代理时返回空串，后面会走 trust_env。"""
        self.assertEqual(proxy(None), "")
        self.assertEqual(proxy({}), "")

    def test_proxy_is_stripped(self):
        """代理地址两边的空白要去掉，避免拼出坏地址。"""
        self.assertEqual(proxy({"proxy": "  http://proxy.example:8080  "}), "http://proxy.example:8080")


if __name__ == "__main__":
    unittest.main()
