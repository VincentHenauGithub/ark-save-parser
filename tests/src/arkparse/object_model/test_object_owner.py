"""The loose comparison of owners, and `==`, which stays the same."""
import pytest

from arkparse.object_model.misc.object_owner import ObjectOwner


def _owner(tribe=None, player=None) -> ObjectOwner:
    owner = ObjectOwner()
    owner.tribe_id, owner.id_ = tribe, player
    return owner


@pytest.mark.parametrize("one, other, same", [
    (_owner(1, 5), _owner(1, 5), True),
    (_owner(1, 5), _owner(1), True),
    (_owner(1, 5), _owner(), True),
    (_owner(1), _owner(2), False),
    (_owner(1, 5), _owner(1, 6), False),
    (_owner(1, 5), None, False),
])
def test_a_missing_id_fits_everybody(one, other, same):
    assert one.matches_or_unknown(other) is same
    assert (one == other) is same
