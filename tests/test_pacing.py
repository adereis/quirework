"""Pacing hands control back before an account's week is gone.

A command that runs seats has no idea how much of the account is left, and
a provider says so only once it is gone. These tests pin the decisions made
in between: where each window's pause line stands, when a held window lets
go, how a budget is counted, what a stop says to the operator, and that
waiting happens only when the operator asked for it.

Every reading here is fictitious: invented percentages, resets and models.
"""

import json

import pytest

from quirework.providers import pacing, quota

NOW = 2_000_000_000
HOUR = 3600


def settings(**overrides):
    return pacing.merged(overrides)


def reading(
    five=None, week=None, five_reset=NOW + 2 * HOUR, week_reset=NOW + 3 * 24 * HOUR
):
    return pacing.Reading(
        dict(five_hour=(five, five_reset), seven_day=(week, week_reset)), NOW
    )


class Clock:
    def __init__(self, now=NOW):
        self.now = now
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def pacer(tmp_path, clock=None, **overrides):
    clock = clock or Clock()
    return pacing.Pacer(
        overrides,
        state_dir=lambda harness: tmp_path / "state" / harness,
        clock=clock,
        sleep=clock.sleep,
        probe=lambda: None,
    )


def keep(tmp_path, harness, value):
    pacing.save(tmp_path / "state" / harness, harness, value)


# --------------------------------------------------------------------------- #
# settings
# --------------------------------------------------------------------------- #
def test_the_defaults_are_the_usage_pacing_lines():
    found = pacing.merged()
    assert (found["five_hour"], found["weekly"], found["weekly_late"]) == (95, 95, 98)
    assert (found["late_hours"], found["free_hours"]) == (16, 2)
    assert (found["advise_at"], found["max_parallel"]) == (50, 3)
    assert found["on_pause"] == "stop", "nobody waits unless they asked to"
    assert found["enabled"] is True and found["budget"] == 0


def test_layers_override_in_order_and_flags_win(monkeypatch):
    found = pacing.configured(
        type("Args", (), dict(pacing=["weekly=99", "on_pause=wait"], no_pacing=False)),
        user=dict(weekly=90, budget=20),
        project=dict(weekly=92),
    )
    assert (found["weekly"], found["budget"], found["on_pause"]) == (99, 20, "wait")
    off = pacing.configured(
        type("Args", (), dict(pacing=[], no_pacing=True)), user={}, project={}
    )
    assert off["enabled"] is False


@pytest.mark.parametrize(
    "bad",
    [
        dict(weeky=90),
        dict(weekly=0),
        dict(weekly=101),
        dict(on_pause="sometimes"),
        dict(enabled="yes"),
        dict(max_parallel=0),
        dict(free_hours=20, late_hours=16),
    ],
)
def test_a_setting_that_cannot_mean_anything_is_refused(bad):
    with pytest.raises(ValueError, match="pacing"):
        pacing.merged(bad)


def test_a_flag_is_typed_as_the_file_would_type_it():
    assert pacing.parse_override("budget=12.5") == dict(budget=12.5)
    assert pacing.parse_override("enabled=off") == dict(enabled=False)
    with pytest.raises(ValueError, match="KEY=VALUE"):
        pacing.parse_override("weekly")


def test_the_per_user_file_holds_pacing(tmp_path, monkeypatch):
    from quirework import project

    config = tmp_path / "config"
    (config / "quirework").mkdir(parents=True)
    (config / "quirework" / "config.toml").write_text(
        '[pacing]\nweekly = 90\non_pause = "wait"\n'
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    assert project.user_settings()["pacing"] == dict(weekly=90, on_pause="wait")


# --------------------------------------------------------------------------- #
# lines and releases
# --------------------------------------------------------------------------- #
def test_the_weekly_line_rises_as_its_reset_nears_and_then_goes():
    s = settings()
    assert pacing.pause_line(s, "seven_day", NOW + 40 * HOUR, NOW) == 95
    assert pacing.pause_line(s, "seven_day", NOW + 10 * HOUR, NOW) == 98
    assert pacing.pause_line(s, "seven_day", NOW + 1 * HOUR, NOW) is None
    assert pacing.pause_line(s, "five_hour", NOW + 1 * HOUR, NOW) == 95


def test_a_weekly_pause_lifts_when_the_line_passes_above_the_usage():
    """96% with 20 hours left pauses, and lifts at the 16-hour mark, at 98%."""
    s, reset = settings(), NOW + 20 * HOUR
    held, until = pacing.release(s, "seven_day", 96, reset, NOW)
    assert held and until == reset - 16 * HOUR
    held, until = pacing.release(s, "seven_day", 99, reset, NOW)
    assert held and until == reset - 2 * HOUR
    held, until = pacing.release(s, "seven_day", 100, reset, NOW)
    assert held and until == reset, "a window at its limit holds to the reset"


def test_a_reading_of_a_window_already_reset_holds_nothing():
    s = settings()
    assert pacing.release(s, "five_hour", 99, NOW - 1, NOW) == (False, None)


def test_a_line_of_100_means_only_the_limit():
    s = settings(weekly=100, weekly_late=100)
    assert pacing.verdict(s, reading(week=99.5), NOW).state == "ok"
    assert pacing.verdict(s, reading(week=100), NOW).state == "pause"


def test_past_half_the_five_hour_window_the_command_paces():
    found = pacing.verdict(settings(), reading(five=62, week=10), NOW)
    assert (found.state, found.key) == ("pace", "five_hour")


def test_the_window_that_holds_longest_decides():
    found = pacing.verdict(settings(), reading(five=97, week=96), NOW)
    assert found.key == "seven_day"


def test_a_spent_budget_stops_whatever_the_lines_say():
    found = pacing.verdict(settings(budget=10), reading(week=40), NOW, spent=10.5)
    assert found.state == "budget"
    assert pacing.verdict(settings(), reading(week=40), NOW, spent=99).state == "ok"


# --------------------------------------------------------------------------- #
# readings
# --------------------------------------------------------------------------- #
def test_a_claude_stream_reports_both_windows_on_every_turn():
    stream = [
        dict(
            type="rate_limit_event",
            rate_limit_info=dict(
                status="allowed_warning",
                rateLimitType="seven_day",
                utilization=0.81,
                resetsAt=NOW + 50 * HOUR,
                unifiedWindows=dict(
                    five_hour=dict(utilization=0.12, resetsAt=NOW + HOUR),
                    seven_day=dict(utilization=0.8, resetsAt=NOW + 50 * HOUR),
                ),
            ),
        )
    ]
    found = pacing.from_claude(stream, NOW)
    assert found.windows["five_hour"] == (12.0, NOW + HOUR)
    assert found.windows["seven_day"] == (81.0, NOW + 50 * HOUR)


def test_a_claude_refusal_fills_the_window_that_refused():
    stream = [
        dict(
            type="rate_limit_event",
            rate_limit_info=dict(
                status="rejected", rateLimitType="five_hour", resetsAt=NOW + HOUR
            ),
        )
    ]
    assert pacing.from_claude(stream, NOW).windows["five_hour"] == (100.0, NOW + HOUR)


def test_a_codex_rollout_reports_the_plan_windows_and_nothing_else():
    def row(limit_id, used):
        return dict(
            type="event_msg",
            payload=dict(
                type="token_count",
                rate_limits=dict(
                    limit_id=limit_id,
                    primary=dict(
                        used_percent=used, window_minutes=300, resets_at=NOW + HOUR
                    ),
                    secondary=dict(
                        used_percent=used / 2,
                        window_minutes=10080,
                        resets_at=NOW + 90 * HOUR,
                    ),
                ),
            ),
        )

    found = pacing.from_codex([row("codex", 40.0), row("premium", 99.0)], NOW)
    assert found.windows["five_hour"] == (40.0, NOW + HOUR)
    assert found.windows["seven_day"] == (20.0, NOW + 90 * HOUR)


AGY_USAGE = dict(
    command=dict(
        name="usage",
        data=dict(
            groups=[
                dict(
                    name="Lantern Models",
                    description="Models within this group: Lantern 2 Wick, Lantern 2 Glass",
                    buckets=[
                        dict(
                            window="weekly",
                            remaining_fraction=0.25,
                            reset_time="2033-05-20T11:00:00Z",
                        ),
                        dict(
                            window="5h",
                            remaining_fraction=0.9,
                            reset_time="2033-05-18T03:00:00Z",
                        ),
                    ],
                ),
                dict(
                    name="Other models",
                    description="Models within this group: Kestrel 1.5",
                    buckets=[
                        dict(window="weekly", disabled=True, remaining_fraction=1)
                    ],
                ),
            ]
        ),
    )
)


def test_agy_reports_the_group_a_model_draws_on():
    group, found = pacing.from_agy(AGY_USAGE, "lantern-2-wick-high", NOW)
    assert group == "Lantern Models"
    assert found.windows["seven_day"][0] == 75.0
    assert found.windows["five_hour"][0] == pytest.approx(10.0)
    assert pacing.from_agy(AGY_USAGE, "kestrel-1-5-low", NOW) == ("Other models", None)
    assert pacing.from_agy(AGY_USAGE, "unknown-model", NOW) == (None, None)


def test_agy_states_its_reset_as_a_span_and_the_stop_carries_it(tmp_path):
    record = tmp_path / "events.jsonl"
    record.write_text(
        json.dumps(
            dict(
                event="result",
                result=dict(
                    status="ERROR",
                    error="Individual quota reached. Resets in 2h10m5s.",
                    usage=dict(output_tokens=0),
                ),
            )
        )
        + "\n"
    )
    stop = quota.classify("agy", record)
    stamped = record.stat().st_mtime
    assert stop["resets_at"] == int(stamped + 2 * HOUR + 10 * 60 + 5)
    assert quota.agy_reset("it refreshes in 2 days, 3 hours.", 0) == 51 * HOUR
    assert quota.agy_reset("Individual quota reached.", 0) is None


def test_a_newer_reading_kept_is_never_replaced_by_an_older_one(tmp_path):
    directory = tmp_path / "state"
    pacing.save(
        directory, "claude", pacing.Reading(dict(seven_day=(60, None)), NOW + 10)
    )
    kept = pacing.save(
        directory, "claude", pacing.Reading(dict(seven_day=(40, None)), NOW)
    )
    assert kept.windows["seven_day"][0] == 60


# --------------------------------------------------------------------------- #
# the gate
# --------------------------------------------------------------------------- #
def test_past_a_pause_line_nothing_is_launched_and_control_comes_back(tmp_path):
    keep(tmp_path, "claude", reading(five=20, week=96))
    with pytest.raises(pacing.Stop) as stopped:
        pacer(tmp_path).gate("claude", who="seat ada", resume="quirework continue x")
    stop = stopped.value
    assert stop.kind == "paced" and stop.window == "seven_day"
    text = pacing.notice(stop.record())
    assert "seat ada was not started" in text
    assert "weekly window is at 96%, at or past its 95% pause line" in text
    assert "continue: quirework continue x" in text
    assert "resets:" in text and "(in " in text


def test_below_every_line_the_gate_lets_the_turn_go(tmp_path):
    keep(tmp_path, "claude", reading(five=30, week=50))
    assert pacer(tmp_path).gate("claude") is None


def test_with_nothing_read_yet_the_turn_goes(tmp_path):
    assert pacer(tmp_path).gate("codex") is None


def test_pacing_off_ignores_the_lines(tmp_path):
    keep(tmp_path, "claude", reading(week=99))
    assert pacer(tmp_path, enabled=False).gate("claude") is None


def test_wait_sleeps_through_a_pause_and_says_so(tmp_path, capsys):
    clock = Clock()
    keep(tmp_path, "claude", reading(five=97, five_reset=NOW + HOUR))
    pacer(tmp_path, clock, on_pause="wait").gate("claude", who="seat ada")
    assert clock.now >= NOW + HOUR + 120, "slept to the reset and the margin"
    assert "pacing: waiting until" in capsys.readouterr().err


def test_wait_never_sleeps_on_a_pause_with_no_stated_end(tmp_path):
    keep(tmp_path, "claude", reading(five=99, five_reset=None))
    with pytest.raises(pacing.Stop):
        pacer(tmp_path, on_pause="wait").gate("claude")


def test_a_budget_counts_from_where_the_command_began(tmp_path):
    p = pacer(tmp_path, budget=5)
    keep(tmp_path, "claude", reading(week=40))
    p.gate("claude")
    keep(
        tmp_path,
        "claude",
        pacing.Reading(dict(seven_day=(44, NOW + 72 * HOUR)), NOW + 1),
    )
    p.gate("claude")
    keep(
        tmp_path,
        "claude",
        pacing.Reading(dict(seven_day=(45.5, NOW + 72 * HOUR)), NOW + 2),
    )
    with pytest.raises(pacing.Stop) as stopped:
        p.gate("claude", who="seat ada")
    assert stopped.value.kind == "budget" and stopped.value.spent == 5.5
    assert "a new command starts a new budget" in pacing.notice(stopped.value.record())
    # A new command is a new budget.
    assert pacer(tmp_path, budget=5).gate("claude") is None


def test_a_turn_s_own_stream_is_what_the_next_gate_reads(tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    (record / "events.jsonl").write_text(
        json.dumps(
            dict(
                type="rate_limit_event",
                rate_limit_info=dict(
                    status="allowed",
                    unifiedWindows=dict(
                        five_hour=dict(utilization=0.97, resetsAt=NOW + HOUR)
                    ),
                ),
            )
        )
        + "\n"
    )
    p = pacer(tmp_path)
    p.observe("claude", "fixture-model", record=record)
    with pytest.raises(pacing.Stop):
        p.gate("claude")


# --------------------------------------------------------------------------- #
# a provider's own refusal
# --------------------------------------------------------------------------- #
def test_a_refusal_hands_back_with_the_provider_s_reset(tmp_path):
    detail = dict(
        phase="refused", scope="five_hour", resets_at=NOW + HOUR, detail="limit"
    )
    with pytest.raises(pacing.Stop) as stopped:
        pacer(tmp_path).stopped("claude", None, detail, who="seat ada", resume="go on")
    assert stopped.value.kind == "refused" and stopped.value.until == NOW + HOUR
    # And the account is now known to be full until then.
    with pytest.raises(pacing.Stop):
        pacer(tmp_path).gate("claude")


def test_an_interruption_says_the_work_is_kept(tmp_path):
    detail = dict(phase="interrupted", scope="quota", resets_at=None)
    with pytest.raises(pacing.Stop) as stopped:
        pacer(tmp_path, on_pause="wait").stopped("agy", None, detail)
    text = pacing.notice(stopped.value.record())
    assert "partial work are kept" in text
    assert "the provider stated no reset" in text


def test_wait_waits_out_a_refusal_that_names_its_reset(tmp_path):
    clock = Clock()
    detail = dict(phase="refused", scope="quota", resets_at=NOW + 600)
    assert pacer(tmp_path, clock, on_pause="wait").stopped("codex", None, detail)
    assert clock.now >= NOW + 720


def test_the_exit_status_says_limit_only_when_nothing_failed():
    assert pacing.exit_status(["stop"], []) == pacing.EXIT_QUOTA == 75
    assert pacing.exit_status(["stop"], ["broken"]) == 1
    assert pacing.exit_status([], []) == 0


# --------------------------------------------------------------------------- #
# the parallel cap
# --------------------------------------------------------------------------- #
def test_past_the_advisory_line_the_cap_applies(tmp_path):
    keep(tmp_path, "claude", reading(five=60))
    p = pacer(tmp_path)
    assert p.cap("claude") == 3
    assert pacer(tmp_path, max_parallel=2).cap("claude") == 2
    keep(tmp_path, "codex", reading(five=10))
    assert p.cap("codex") is None


def test_a_slot_waits_for_room_under_the_cap(tmp_path):
    import threading

    keep(tmp_path, "claude", reading(five=60))
    p = pacer(tmp_path, max_parallel=1)
    inside, release, second = threading.Event(), threading.Event(), threading.Event()

    def first():
        with p.slot("claude"):
            inside.set()
            release.wait(5)

    def later():
        with p.slot("claude"):
            second.set()

    a = threading.Thread(target=first)
    a.start()
    assert inside.wait(5)
    b = threading.Thread(target=later)
    b.start()
    assert not second.wait(0.3), "the second seat waits while the first runs"
    release.set()
    assert second.wait(5)
    a.join()
    b.join()
