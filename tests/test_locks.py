from robot_fleet.locks import LockTable


def test_all_or_nothing():
    t = LockTable()
    assert t.try_acquire("g1", ["x", "y"])
    assert not t.try_acquire("g2", ["y", "z"])
    assert t.holder("z") is None            # nothing of g2 was taken
    assert t.held_by("g1") == {"x", "y"}


def test_reacquire_and_release():
    t = LockTable()
    t.try_acquire("g1", ["x"])
    assert t.try_acquire("g1", ["x", "y"])
    assert t.release("g1") == ["x", "y"]
    assert t.holder("x") is None and t.release("g1") == []


def test_no_deadlock_opposite_order():
    t = LockTable()
    # two goals ask for the same two places in opposite order: one wins whole, the other waits whole
    assert t.try_acquire("g1", ["a", "b"])
    assert not t.try_acquire("g2", ["b", "a"])
    assert t.held_by("g2") == frozenset()
    t.release("g1")
    assert t.try_acquire("g2", ["b", "a"])


def test_operator_release_only_way_for_lost():
    t = LockTable()
    t.try_acquire("g1", ["x"])
    assert not t.try_acquire("g2", ["x"])    # no time-based release exists
    assert t.operator_release("x") == "g1"
    assert t.operator_release("x") is None
    assert t.try_acquire("g2", ["x"])
