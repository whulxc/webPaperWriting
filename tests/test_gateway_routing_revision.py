"""Check the routing configuration passed to normal Gateway entry points."""
from contextlib import nullcontext
from unittest.mock import Mock, patch

import pytest

from paper_studio.gateway.main import Gateway
from paper_studio.security.policy import StudioError


def configs(tmp_path, *, next_revision="rev-a", next_root="state"):
    first = {"state_root": str(tmp_path / "state"), "_config_revision": "rev-a"}
    second = {"state_root": str(tmp_path / next_root), "_config_revision": next_revision}
    return first, second


@pytest.mark.parametrize("entry", ["tool", "resource"])
@pytest.mark.parametrize("change", [{"next_revision": "rev-b"}, {"next_root": "other"}])
def test_binding_change_requires_new_context(tmp_path, entry, change):
    first, second = configs(tmp_path, **change)
    gateway = Gateway(tmp_path / "unused.json")
    gateway.cfg = Mock(side_effect=[first, second])
    gateway._call_locked = Mock()
    gateway.client = Mock()
    with patch("paper_studio.gateway.main.locked", return_value=nullcontext()) as lock:
        with pytest.raises(StudioError) as error:
            if entry == "tool":
                gateway.call("paper_capabilities", {})
            else:
                gateway._handle({"method": "resources/read", "params": {"uri": "example"}})
    assert error.value.code == "CONFIG_CHANGED"
    lock.assert_called_once_with(first, "routing")
    gateway._call_locked.assert_not_called()
    gateway.client.assert_not_called()


def test_stable_revision_uses_fresh_config(tmp_path):
    first, second = configs(tmp_path)
    gateway = Gateway(tmp_path / "unused.json")
    gateway.cfg = Mock(side_effect=[first, second])
    with patch("paper_studio.gateway.main.locked", return_value=nullcontext()):
        with gateway._routing_config() as current:
            assert current is second
