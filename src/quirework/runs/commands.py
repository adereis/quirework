"""Command interface for generic model runs."""

import argparse
import json
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

from quirework.providers import harness
from quirework.providers import pacing
from quirework.runs import engine
from quirework.runs.storage import Held, lock, read


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="quirework sop runs", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser(
        "prepare", help="freeze a plan, its inputs and the executor into a record"
    )
    p.add_argument("plan")
    p.add_argument("record")
    p = sub.add_parser("start", help="run the selected seats' turns in order")
    p.add_argument("record")
    p.add_argument("seats", nargs="*")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--timeout", type=float)
    p.add_argument("--through")
    pacing.add_arguments(p)
    # Retired: 0 is now the default (`on_pause = "stop"`), and any other value
    # asks for `on_pause = "wait"`. Kept so a procedure that still passes it
    # runs instead of failing on an unknown flag.
    p.add_argument("--wait-quota", type=float, default=None, help=argparse.SUPPRESS)
    # The settings the bootstrap resolved, handed to the record's executor,
    # which cannot read the project as the operator's checkout has it.
    p.add_argument("--pacing-settings", default=None, help=argparse.SUPPRESS)
    for name, text in (
        ("inspect", "show each seat's model, policy, progress and warnings"),
        ("verify", "check that the frozen plan, inputs and evidence are unchanged"),
        ("collect", "bank what a submitted turn left, without buying a new answer"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("record")
        if name == "inspect":
            p.add_argument("--prompts", action="store_true")
    p = sub.add_parser("export", help="copy answers and curated receipts out")
    p.add_argument("record")
    p.add_argument("destination")
    p.add_argument(
        "--partial",
        action="store_true",
        help="release the seats that finished; the receipt records "
        "each seat's completeness",
    )
    p.add_argument(
        "--flat",
        action="store_true",
        help="one seat's files straight into the destination, outputs under "
        "their own names, with a receipt for that seat alone",
    )
    p = sub.add_parser(
        "retry", help="resubmit a turn after a provable rejection without an answer"
    )
    p.add_argument("record")
    p.add_argument("seat")
    p.add_argument("turn")
    p = sub.add_parser(
        "continue",
        help="continue a stopped turn in its own session; `start` then resumes it",
    )
    p.add_argument("record")
    p.add_argument("seat")
    p.add_argument("turn")
    p.add_argument(
        "--reason", required=True, help="what the record showed, kept in the receipt"
    )
    p = sub.add_parser(
        "import", help="record an answer made outside the run, with its provenance"
    )
    p.add_argument("record")
    p.add_argument("seat")
    p.add_argument("turn")
    p.add_argument("answer")
    p.add_argument("--provenance", required=True)
    p = sub.add_parser(
        "adopt",
        help="move a prepared record onto the installed engine, keeping the "
        "one it froze",
    )
    p.add_argument("record")
    p.add_argument(
        "--reason",
        required=True,
        help="why the record cannot go on under its engine; kept with the adoption",
    )
    p = sub.add_parser("observe", help="report warnings and policy violations")
    p.add_argument("record")
    p = sub.add_parser(
        "watch", help="follow the run as it goes: turns, files and answers"
    )
    p.add_argument("record")
    p.add_argument("--thinking", action="store_true", help="show the seats' reasoning")
    p.add_argument("--poll", type=float, default=1.0)
    p.add_argument("--width", type=int, default=None)
    p = sub.add_parser(
        "check-coverage", help="check a ledger against the population it covers"
    )
    p.add_argument("population")
    p.add_argument("ledger")
    p.add_argument("--partial", action="store_true")
    p.add_argument("--status", action="append")
    p.add_argument("--require", action="append", default=[])
    p = sub.add_parser("capabilities", help="what each harness can provide")
    args = parser.parse_args(argv)
    try:
        if args.action == "observe":
            from quirework.runs.observe import observe

            result = observe(args.record)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return int(
                any(
                    s.get("warnings") or s.get("policy_violations")
                    for s in result["seats"].values()
                )
            )
        if args.action == "watch":
            # Read-only, from the installed package rather than the record's
            # frozen executor, like `observe`: following a run changes nothing.
            from quirework.runs import feed

            following = feed.RunFeed(
                args.record, show=feed.Show(thinking=args.thinking), width=args.width
            )
            print("\n".join(following.header()), file=sys.stderr)
            try:
                feed.watch(following, poll=args.poll)
            except KeyboardInterrupt:
                pass
            return 0
        if args.action == "check-coverage":
            from quirework.runs.coverage import check

            result = check(
                args.population,
                args.ledger,
                partial=args.partial,
                statuses=args.status,
                require=args.require,
            )
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0 if result["valid"] else 1
        if args.action == "prepare":
            result = engine.prepare(args.plan, args.record)
        elif args.action == "adopt":
            # Done here and never handed to the record's engine: the engine
            # being replaced does not know the command, and must not be the
            # one deciding whether it is replaced.
            result = engine.adopt(args.record, args.reason)
        elif args.action == "capabilities":
            result = harness.CAPABILITIES
        else:
            args.record = str(Path(args.record).expanduser().resolve())
            forwarded = [args.action, args.record]
            if args.action == "start":
                forwarded += args.seats + ["--jobs", str(args.jobs)]
                if args.timeout is not None:
                    forwarded += ["--timeout", str(args.timeout)]
                if args.through:
                    forwarded += ["--through", args.through]
                forwarded += pacing_arguments(args)
            elif args.action == "export":
                args.destination = str(Path(args.destination).expanduser().resolve())
                forwarded += [args.destination]
                if args.partial:
                    forwarded += ["--partial"]
                # Forwarded only when chosen: a record frozen before this flag
                # existed has no parser for it.
                if args.flat:
                    forwarded += ["--flat"]
            elif args.action == "inspect" and args.prompts:
                forwarded += ["--prompts"]
            elif args.action == "retry":
                forwarded += [args.seat, args.turn]
            elif args.action == "continue":
                forwarded += [args.seat, args.turn, "--reason", args.reason]
            elif args.action == "import":
                args.answer = str(Path(args.answer).expanduser().resolve())
                args.provenance = str(Path(args.provenance).expanduser().resolve())
                forwarded += [
                    args.seat,
                    args.turn,
                    args.answer,
                    "--provenance",
                    args.provenance,
                ]
            # `start` tells its progress on stderr as it happens. Only the
            # bootstrap does: the frozen executor it hands the run to may be
            # this same code, and the run would then be told twice.
            if args.action == "start" and not engine.inside_executor(args.record):
                from quirework.runs import feed

                narrating = feed.narrating(
                    feed.RunFeed(args.record, history="none", show=feed.BRIEF)
                )
            else:
                narrating = nullcontext()
            with narrating:
                code = engine.frozen_dispatch(args.record, forwarded)
            if code is not None:
                return code
            run = engine.Run(args.record)
            if args.action == "inspect":
                result = run.inspect(prompts=args.prompts)
            elif args.action in ("retry", "continue", "import"):
                if args.seat not in run.seats or args.turn not in {
                    t["id"] for t in run.seats[args.seat]["turns"]
                }:
                    raise ValueError("unknown seat or turn")
                # The seat's own lock, the one `start` holds while it runs the
                # seat, so other seats may run while this one is repaired.
                with lock(run.root / "locks" / f"{args.seat}.lock"):
                    run.verify()
                    if args.action == "retry":
                        result = engine.retry(run, args.seat, args.turn)
                    elif args.action == "continue":
                        result = engine.continue_turn(
                            run, args.seat, args.turn, args.reason
                        )
                    else:
                        result = engine.import_answer(
                            run,
                            args.seat,
                            args.turn,
                            args.answer,
                            read(args.provenance),
                        )
            elif args.action == "verify":
                result = dict(integrity=run.verify(), **run.inspect())
            elif args.action == "export":
                result = run.export(
                    args.destination, partial=args.partial, flat=args.flat
                )
                if args.partial and (unstarted := run.not_started()):
                    print(
                        "run: these declared seats never started and are not "
                        f"in the export: {', '.join(unstarted)}. A bare "
                        "`start` would run them.",
                        file=sys.stderr,
                    )
            elif args.action == "collect":
                result = {}
                for name, spec in run.seats.items():
                    state = run.state(name)
                    if state["pending"]:
                        index = next(
                            i
                            for i, t in enumerate(spec["turns"])
                            if t["id"] == state["pending"]["turn"]
                        )
                        # A seat another `start` is running is that
                        # operator's to bank, and the others are still ours.
                        try:
                            with lock(run.root / "locks" / f"{name}.lock"):
                                result[name] = run.collect_turn(name, index)
                        except Held:
                            result[name] = engine.HELD
            else:
                result = run.run(
                    args.seats,
                    args.jobs,
                    args.timeout,
                    args.through,
                    pacer=pacing.Pacer(resolved_pacing(args)),
                )
                print(json.dumps(result, indent=2))
                stopped = [
                    v for v in result.values() if v.startswith(engine.QUOTA_STOPPED)
                ]
                failed = [
                    v
                    for v in result.values()
                    if v not in ("completed", "paused", engine.HELD)
                    and v not in stopped
                ]
                return pacing.exit_status(stopped, failed)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"run: {exc}", file=sys.stderr)
        return 2


def resolved_pacing(args):
    """The pacing settings for this `start`: handed over, or read here."""
    if args.pacing_settings:
        return json.loads(args.pacing_settings)
    settings = pacing.configured(args)
    if args.wait_quota is not None:
        print(
            "run: --wait-quota is retired; use --pacing on_pause=wait to wait "
            "for a reset, or nothing to stop at a limit",
            file=sys.stderr,
        )
        settings["on_pause"] = "wait" if args.wait_quota > 0 else "stop"
    return settings


def pacing_arguments(args):
    """What `start` hands the record's current engine about pacing.

    An engine that knows pacing gets the settings resolved here, where the
    operator's per-user file, project and flags are. One frozen before pacing
    existed has no parser for them; it does know `--wait-quota`, whose
    default there waits six hours, so it is told 0 unless the operator asked
    to wait. Older still, it is told nothing it could not parse.
    """
    settings = resolved_pacing(args)
    executor = engine.current_engine(args.record) / "src/quirework"
    if (executor / "providers/pacing.py").is_file():
        return ["--pacing-settings", json.dumps(settings)]
    print(
        "run: this record's executor predates pacing, so no pause line, cap "
        "or budget applies to it; a provider's limit "
        + ("is waited out" if settings["on_pause"] == "wait" else "stops it"),
        file=sys.stderr,
    )
    try:
        knows_wait = '"--wait-quota"' in (executor / "runs/commands.py").read_text()
    except OSError:
        knows_wait = False
    if knows_wait and settings["on_pause"] == "stop":
        return ["--wait-quota", "0"]
    return []
