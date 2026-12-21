from types import SimpleNamespace
from unittest.mock import patch

import pytest

from computer.ui_inspection import inspect_window, UIInspectionError


def window(title):
    return SimpleNamespace(element_info=SimpleNamespace(name=title), descendants=lambda: [])


def test_partial_title():
    desktop = SimpleNamespace(windows=lambda: [window("*i am ironman - Notepad")])
    with patch("computer.ui_inspection._get_desktop", return_value=desktop):
        assert inspect_window("notepad")["window"] == "*i am ironman - Notepad"


def test_ambiguous_title():
    desktop = SimpleNamespace(windows=lambda: [window("One - Notepad"), window("Two - Notepad")])
    with patch("computer.ui_inspection._get_desktop", return_value=desktop):
        with pytest.raises(UIInspectionError, match="Multiple windows"):
            inspect_window("Notepad")


def test_exact_title_preferred():
    desktop = SimpleNamespace(windows=lambda: [window("Notepad"), window("Other - Notepad")])
    with patch("computer.ui_inspection._get_desktop", return_value=desktop):
        assert inspect_window("Notepad")["window"] == "Notepad"
