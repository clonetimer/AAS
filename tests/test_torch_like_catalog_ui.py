"""Accessible entry points on the production plugin management page."""
from pathlib import Path
import re


def test_catalog_and_installed_plugin_search_are_separately_labelled():
    page = (Path(__file__).resolve().parents[1] / "web/visualization/plugins.html").read_text(encoding="utf-8")
    assert re.search(r'<label\b[^>]*for="torchLikeSearch"[^>]*>[^<]*torch_like', page)
    assert re.search(r'<input\b(?=[^>]*id="torchLikeSearch")(?=[^>]*type="search")', page)
    assert re.search(r'<[^>]+\bid="torchLikeCount"[^>]*aria-live="polite"', page)
    assert re.search(r'<input\b(?=[^>]*id="pluginSearch")(?=[^>]*aria-label="搜索已安装插件")', page)


def test_installed_search_waits_for_the_plugin_registry():
    page = (Path(__file__).resolve().parents[1] / "web/visualization/plugins.html").read_text(encoding="utf-8")
    assert re.search(r'<input\b(?=[^>]*id="pluginSearch")(?=[^>]*\bdisabled\b)', page)
