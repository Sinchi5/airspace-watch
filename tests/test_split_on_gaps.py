"""What split_on_gaps must do."""

from datetime import timedelta

from airspace_watch.contact import split_on_gaps
from tests.helpers import at

MINUTE = timedelta(seconds=60)


def test_no_points_means_no_pieces():
    assert split_on_gaps([], MINUTE) == []


def test_one_point_is_one_piece():
    p = at(0)
    assert split_on_gaps([p], MINUTE) == [[p]]


def test_no_long_gap_keeps_one_piece():
    track = [at(0), at(10), at(20)]
    assert split_on_gaps(track, MINUTE) == [track]


def test_a_long_silence_splits_the_track():
    a, b, c, d = at(0), at(10), at(500), at(510)
    assert split_on_gaps([a, b, c, d], MINUTE) == [[a, b], [c, d]]


def test_a_gap_of_exactly_the_limit_does_not_split():
    a, b = at(0), at(60)
    assert split_on_gaps([a, b], MINUTE) == [[a, b]]


def test_a_gap_just_over_the_limit_splits():
    a, b = at(0), at(61)
    assert split_on_gaps([a, b], MINUTE) == [[a], [b]]


def test_every_gap_splits():
    a, b, c, d = at(0), at(100), at(200), at(300)
    assert split_on_gaps([a, b, c, d], MINUTE) == [[a], [b], [c], [d]]


def test_no_point_is_lost_or_repeated():
    track = [at(s) for s in (0, 10, 200, 210, 220, 900)]
    pieces = split_on_gaps(track, MINUTE)
    assert [p for piece in pieces for p in piece] == track
