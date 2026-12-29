"""Run the whole monitoring pipeline with one command.

    python run_monthly.py --month 2026-12      # one reporting month
    python run_monthly.py --all                # every month in config.yaml

Steps: data checks -> exposure and A/E -> reserves -> commentary -> Excel report -> web files.
The synthetic data is generated first if data/raw/ is empty. Each run is logged, with its
duration, in output/run_log.json.
"""
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from time import perf_counter

import pandas as pd

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

import make_assumptions  # noqa: E402
from ae import ae_table  # noqa: E402
from checks import load_raw, months_from_command_line, run_checks, save_table  # noqa: E402
from commentary import write_commentary  # noqa: E402
from export_web import WEB, write_json, write_month, write_site  # noqa: E402
from generate_data import Assumptions, generate, load_config, month_bounds  # noqa: E402
from report_excel import report_path, write_report  # noqa: E402
from reserves import reserve_movement  # noqa: E402

WORKERS = 4         # months processed side by side with --all


def prepare_inputs(cfg):
    """Create the illustrative mortality table and the synthetic data if they are missing."""
    if not (ROOT / cfg["assumptions"]["mortality_file"]).exists():
        make_assumptions.main()
    if not all((ROOT / "data/raw" / name).exists() for name in ("policies.csv", "events.csv")):
        print("No raw data found: generating the synthetic portfolio...")
        generate(cfg, ROOT / "data/raw")


def run_month(month):
    """All steps for one reporting month. Returns its line for the run log."""
    started = perf_counter()
    cfg = load_config()
    assume = Assumptions(cfg)
    raw_policies, raw_events = load_raw()

    policies, events, checks = run_checks(raw_policies, raw_events, month)
    ae = ae_table(policies, events, month, cfg, assume)
    reserves = reserve_movement(policies, events, month, cfg, assume)
    commentary = write_commentary(ae, checks, month, cfg["flags"])
    for name, table in (("checks", checks), ("clean_policies", policies), ("clean_events", events),
                        ("ae", ae), ("reserves", reserves),
                        ("commentary", pd.DataFrame({"commentary": commentary}))):
        save_table(name, month, table)
    path = write_report(report_path(month), month, cfg, assume, policies, events, checks, ae, reserves,
                        commentary)
    write_month(month, path, policies, events, checks, ae, reserves, commentary)

    return {
        "month": month,
        # Rows received up to the reporting month, before any cleaning
        "policy_rows": int((raw_policies["issue_date"] < month_bounds(month)[1]).sum()),
        "event_rows": int((raw_events["event_month"] <= month).sum()),
        "checks_run": len(checks),
        "checks_not_passed": int((checks["status"] != "PASS").sum()),
        "checks_failed": int((checks["status"] == "FAIL").sum()),
        "rows_with_a_problem": int(checks["rows_affected"].sum()),
        "report": path.relative_to(ROOT).as_posix(),
        "seconds": round(perf_counter() - started, 1),
    }


def update_log(lines, seconds):
    """Add this run to output/run_log.json and the copy for the web page.

    Months that were not run keep their earlier line.
    """
    path = ROOT / "output/run_log.json"
    run_at = datetime.now().astimezone().isoformat(timespec="seconds")
    earlier = json.loads(path.read_text(encoding="utf-8")).get("months", {}) if path.exists() else {}
    log = {"last_run": {"run_at": run_at, "months": len(lines), "seconds": seconds},
           "months": dict(sorted({**earlier, **{x["month"]: {**x, "run_at": run_at} for x in lines}}.items()))}
    path.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8", newline="\n")
    write_json(WEB / "data/run_log.json", log)


def main():
    months = months_from_command_line("Run the monthly monitoring pipeline.")
    started = perf_counter()
    cfg = load_config()
    prepare_inputs(cfg)
    if len(months) == 1:
        log = [run_month(months[0])]
    else:
        with ProcessPoolExecutor(max_workers=WORKERS) as pool:
            log = list(pool.map(run_month, months))
    write_site(cfg, *load_raw())
    seconds = round(perf_counter() - started, 1)
    update_log(log, seconds)

    for line in log:
        result = "FAIL - do not use" if line["checks_failed"] else "ok"
        print(f"{line['month']}  {line['seconds']:5.1f} s  {line['checks_run']} checks, "
              f"{line['rows_with_a_problem']} rows with a problem, in-force {result}  -> {line['report']}")
    print(f"Finished {len(log)} month(s) in {seconds} seconds.")


if __name__ == "__main__":
    main()
