import os
import pytest

pytest.importorskip("PySide6")
from odm.app import instance


def test_second_instance_is_refused_until_the_first_releases(tmp_path):
    first = instance.acquire(str(tmp_path))
    assert first is not None
    assert instance.acquire(str(tmp_path)) is None
    first.unlock()
    again = instance.acquire(str(tmp_path))
    assert again is not None
    again.unlock()
