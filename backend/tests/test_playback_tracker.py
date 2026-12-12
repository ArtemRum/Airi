from companion.voice.services.playback_tracker import PlaybackTracker


def test_empty_tracker_is_fully_acknowledged():
    tracker = PlaybackTracker()

    assert tracker.all_acknowledged is True


def test_unacknowledged_segment_returns_false():
    tracker = PlaybackTracker()
    tracker.add("Привет!")

    assert tracker.all_acknowledged is False


def test_all_segments_must_be_acknowledged():
    tracker = PlaybackTracker()

    first = tracker.add("Привет!")
    second = tracker.add("Как дела?")

    assert tracker.all_acknowledged is False

    tracker.acknowledge(first.id)

    assert tracker.all_acknowledged is False

    tracker.acknowledge(second.id)

    assert tracker.all_acknowledged is True