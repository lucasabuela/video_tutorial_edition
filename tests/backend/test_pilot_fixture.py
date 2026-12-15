from backend.pilot_fixture import APPROVED_SHA256, pilot_accepts


def test_only_the_demonstration_is_accepted_by_default() -> None:
    assert pilot_accepts(APPROVED_SHA256, accept_any_recording=False)
    assert not pilot_accepts("a" * 64, accept_any_recording=False)


def test_the_setting_accepts_any_recording() -> None:
    assert pilot_accepts("a" * 64, accept_any_recording=True)
