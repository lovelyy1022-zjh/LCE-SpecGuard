"""Post-trial test pins must reject changes to historical and current sources."""
import pytest

from post_trial import CHANGES, post_trial


@pytest.mark.parametrize("path", sorted(CHANGES))
def test_preserve_historical_sources(path):
    measured, current = CHANGES[path]
    original = {path: measured, "other": "unchanged"}
    expected = post_trial(original)
    assert original[path] == measured
    assert expected == {path: current, "other": "unchanged"}
    assert current != measured
    for value in (current, "unreviewed"):
        with pytest.raises(AssertionError, match="unexpected original digest"):
            post_trial({path: value})
