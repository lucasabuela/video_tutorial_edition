"""The plan format and its rules (decision 0015)."""

import re
import time
from typing import Any

import pytest

from backend.plan.format import (
    MAX_LABEL_CHARACTERS,
    MAX_NOTE_CHARACTERS,
    MAX_PARTS,
    MAX_SPEECH_CHARACTERS,
    STILL_PASSAGES,
    InvalidPlan,
    PlanError,
    RecordingFacts,
    describe,
    spoken_words,
    tool_parameters,
    validate_plan,
)

SENTENCE = "Cliquez sur le bouton Close."
INTRO = "Dans ce tutoriel, vous allez installer 7-Zip."
OUTRO = "Vous savez maintenant installer 7-Zip."
TWO_SECONDS = RecordingFacts(2, [])


def valid_plan() -> dict[str, Any]:
    return {
        "title": "Test",
        "steps": [
            {
                "start": 0,
                "end": 2,
                "title": "Action",
                "narration": SENTENCE,
                "spoken": SENTENCE,
                "zoom": "",
            }
        ],
        "cuts": [],
    }


def plan_with_cards() -> dict[str, Any]:
    plan = valid_plan()
    plan["intro"] = {"narration": INTRO, "spoken": INTRO}
    plan["outro"] = {"narration": OUTRO, "spoken": OUTRO}
    return plan


def errors(plan: Any, recording: RecordingFacts = TWO_SECONDS) -> list[PlanError]:
    with pytest.raises(InvalidPlan) as raised:
        validate_plan(plan, recording)
    return raised.value.errors


def test_a_valid_plan_is_saved_as_the_backend_reads_it() -> None:
    plan = valid_plan()
    plan["steps"][0]["confidence"] = "high"  # unknown fields are dropped
    data = validate_plan(plan, TWO_SECONDS).as_data()
    assert data["steps"][0] == {**valid_plan()["steps"][0], "start": 0.0, "end": 2.0}
    assert "intro" not in data and "confidence" not in data["steps"][0]


def test_plans_saved_before_the_cards_stay_valid() -> None:
    validate_plan(valid_plan(), TWO_SECONDS)
    assert validate_plan(plan_with_cards(), TWO_SECONDS).intro is not None


@pytest.mark.parametrize(
    "plan",
    [
        None,
        {},
        {"title": "Test", "steps": None},
        {"title": "Test", "steps": [None], "cuts": []},
        {"title": " ", "steps": valid_plan()["steps"], "cuts": []},
    ],
)
def test_an_invalid_shape_is_refused(plan: Any) -> None:
    assert errors(plan)


@pytest.mark.parametrize("value", [True, "0", float("nan"), float("inf"), -1])
def test_times_are_finite_numbers(value: Any) -> None:
    plan = valid_plan()
    plan["steps"][0]["start"] = value
    assert [error.location for error in errors(plan)] == [("steps", 0, "start")]


@pytest.mark.parametrize(
    ("spoken", "accepted"),
    [("Cliquez sur « Close ».", False), ("Cliquez sur le bouton « Close ».", True)],
)
def test_short_sentence_is_refused(spoken: str, accepted: bool) -> None:
    plan = valid_plan()
    plan["steps"][0]["spoken"] = spoken
    if accepted:
        validate_plan(plan, TWO_SECONDS)
    else:
        (error,) = errors(plan)
        assert (error.location, error.type) == (("steps", 0, "spoken"), "too_few_words")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n\t ",
        "!!!",
        "! ? ; …",
        "Cliquez sur « Close ».",
        "Installez 7-Zip, puis l'ouvrir",
        "l\u2019archive d'aujourd\u2019hui -- ok",
        "Étape 2 : ouvrez « Paramètres » 3,5 fois",
        "a_b __ _ -_-",
        "🚀 🚀go 🎉🎉 \uff12 \u0663",
        "x\u00a0y\u2003z",  # non-breaking and em spaces separate words
        "!" * 300 + " mot " + "?" * 300,
    ],
)
def test_words_are_counted_as_before(text: str) -> None:
    """The regex used before, quadratic on long punctuation, counted the same."""
    assert spoken_words(text) == len(re.findall(r"\S*\w\S*", text))


def test_a_long_text_without_words_is_counted_quickly() -> None:
    """The API runs this on its event loop: it must stay linear."""
    started = time.perf_counter()
    assert spoken_words("!" * 200_000) == 0
    plan = valid_plan()
    plan["steps"][0]["spoken"] = "!" * 200_000
    (error,) = errors(plan)
    assert error.type == "string_too_long"
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize(
    ("location", "limit"),
    [
        (("title",), MAX_LABEL_CHARACTERS),
        (("steps", 0, "title"), MAX_LABEL_CHARACTERS),
        (("steps", 0, "narration"), MAX_SPEECH_CHARACTERS),
        (("steps", 0, "spoken"), MAX_SPEECH_CHARACTERS),
        (("steps", 0, "zoom"), MAX_NOTE_CHARACTERS),
        (("cuts", 0, "reason"), MAX_NOTE_CHARACTERS),
        (("intro", "narration"), MAX_SPEECH_CHARACTERS),
    ],
)
def test_texts_have_a_length_limit(location: tuple[Any, ...], limit: int) -> None:
    plan = plan_with_cards()
    plan["steps"][0]["end"] = 119  # long enough for the longest speech
    plan["cuts"] = [{"start": 119, "end": 120, "reason": "attente"}]
    recording = RecordingFacts(120, None)
    parent: Any = plan
    for key in location[:-1]:
        parent = parent[key]
    # Words, so that only the length is wrong.
    parent[location[-1]] = ("mot " * limit)[:limit]
    validate_plan(plan, recording)
    parent[location[-1]] += "s"
    assert [(error.location, error.type) for error in errors(plan, recording)] == [
        (location, "string_too_long")
    ]


@pytest.mark.parametrize("group", ["steps", "cuts"])
def test_steps_and_cuts_have_a_count_limit(group: str) -> None:
    plan = valid_plan()
    part = plan["steps"][0] if group == "steps" else {"start": 2, "end": 3}
    plan[group] = [{**part, "reason": "fin"}] * (MAX_PARTS + 1)
    assert [(error.location, error.type) for error in errors(plan)] == [
        ((group,), "too_long")
    ]


def test_intro_and_conclusion_are_optional_but_checked() -> None:
    plan = plan_with_cards()
    plan["intro"]["spoken"] = "Installez 7-Zip."
    assert [str(error) for error in errors(plan)] == [
        "intro, spoken: needs at least 5 words, the voice garbles shorter sentences"
    ]
    plan["outro"] = {"spoken": OUTRO}
    assert ("outro", "narration") in [error.location for error in errors(plan)]
    plan = plan_with_cards()
    plan["outro"]["spoken"] = "Vous savez " * 20
    (error,) = errors(plan)
    assert error.type == "too_long" and "more than 160 characters" in error.message


def test_texts_must_not_be_empty() -> None:
    plan = valid_plan()
    plan["steps"][0]["title"] = "  "
    plan["steps"][0]["narration"] = ""
    assert {(error.location[-1], error.type) for error in errors(plan)} == {
        ("title", "empty_text"),
        ("narration", "empty_text"),
    }


def test_steps_exist_and_are_in_order() -> None:
    assert errors({"title": "Test", "steps": [], "cuts": []})[0].type == "no_step"
    plan = valid_plan()
    plan["steps"] = [{**plan["steps"][0], "start": 1}, plan["steps"][0]]
    assert errors(plan)[0].type == "not_chronological"


def test_a_step_ends_after_it_starts_and_fits_its_speech() -> None:
    plan = valid_plan()
    plan["steps"][0]["end"] = 0
    assert errors(plan)[0].type == "end_not_after_start"
    plan = valid_plan()
    plan["steps"][0]["spoken"] = SENTENCE * 5  # about 8 s of speech for 2 s
    assert errors(plan)[0].type == "too_much_speech"


def test_steps_and_cuts_cover_the_recording_once() -> None:
    plan = valid_plan()
    plan["cuts"] = [{"start": 2.5, "end": 4, "reason": "attente"}]
    found = errors(plan, RecordingFacts(4, []))
    assert [(error.location, error.type) for error in found] == [
        (("cuts", 0, "start"), "gap_or_overlap")
    ]
    plan["cuts"][0]["start"] = 2.05  # within the 0.11 s tolerance
    validate_plan(plan, RecordingFacts(4, []))
    assert [error.type for error in errors(plan, RecordingFacts(5, []))] == [
        "wrong_end"
    ]
    assert "beyond_recording" in [
        error.type for error in errors(plan, RecordingFacts(3, []))
    ]


def test_still_waiting_is_refused_only_when_the_passages_are_known() -> None:
    plan = valid_plan()
    plan["steps"][0]["end"] = 10
    still = RecordingFacts(10, [(2, 9)])
    (error,) = errors(plan, still)
    assert (error.location, error.type) == (("steps", 0), "too_much_waiting")
    validate_plan(plan, RecordingFacts(10, None))


def test_errors_name_their_place_as_users_count() -> None:
    assert describe(("steps", 1, "spoken")) == "step 2, spoken"
    assert describe(("intro", "spoken")) == "intro, spoken"
    assert describe(()) == "plan"
    error = PlanError(("cuts", 0, "start"), "gap_or_overlap", "gap")
    assert error.as_data() == {
        "location": ["cuts", 0, "start"],
        "type": "gap_or_overlap",
        "message": "gap",
    }


def test_still_passages_are_read_back_from_json() -> None:
    assert STILL_PASSAGES.validate_python([[1, 2.5]]) == [(1.0, 2.5)]
    with pytest.raises(ValueError):
        STILL_PASSAGES.validate_python([[1, float("nan")]])


def speech() -> dict[str, Any]:
    text = {"type": "string"}
    return {
        "type": "object",
        "properties": {"narration": text, "spoken": text},
        "required": ["narration", "spoken"],
    }


def test_the_model_tool_keeps_the_schema_written_before_0015() -> None:
    """The dict that experiments/editing_agent/plan.py sent until decision 0015."""
    number, string = {"type": "number"}, {"type": "string"}

    def items(**properties: Any) -> dict[str, Any]:
        return {
            "type": "array",
            "items": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
            },
        }

    properties = {
        "title": string,
        "steps": items(
            start=number,
            end=number,
            title=string,
            narration=string,
            spoken=string,
            zoom=string,
        ),
        "cuts": items(start=number, end=number, reason=string),
        "intro": speech(),
        "outro": speech(),
    }
    assert tool_parameters() == {
        "type": "object",
        "properties": properties,
        "required": list(properties),
    }
