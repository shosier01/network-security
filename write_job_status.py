"""Write asn_download_list.md, a summary of the latest workflow run.

Run by .github/workflows/sync-cidrs.yml after every run, pass or fail.
The file is replaced each time, so it only ever describes the latest run.
"""
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DOWNLOAD_SCRIPT = "update_cidrs.py"
LISTS = ("allowed_ipv4.txt", "allowed_ipv6.txt")
STATUS_FILE = "asn_download_list.md"
LOCAL_TZ = ZoneInfo("America/New_York")
TRIGGERS = {"schedule": "Scheduled", "workflow_dispatch": "Started manually"}
TRACEBACK_NOISE = ("Traceback ", "The above exception", "During handling of")

def local_time(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %I:%M:%S %p %Z")

def describe_result(first: str, retry: str) -> str:
    if first == "success":
        return "✅ Succeeded"
    if retry == "success":
        return "✅ Succeeded on the 10-minute retry"
    if first == "failure":
        return "❌ Failed (first try and 10-minute retry)"
    return "❌ Failed before the download started"

def read_asns() -> str:
    """Read the ASNs as text, so this still works if the download script is broken."""
    return ", ".join(re.findall(r'^\s*"(AS\d+)"', Path(DOWNLOAD_SCRIPT).read_text(encoding="utf-8"), re.M))

def read_messages(path: Path) -> list[str]:
    """Return the script's messages and errors, without traceback details."""
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [l for l in lines if l.strip() and not l[0].isspace() and not l.startswith(TRACEBACK_NOISE)]

def describe_list(name: str) -> str:
    """Return a table row comparing a list with its last committed version."""
    path = Path(name)
    new = set(path.read_text().split()) if path.is_file() else set()
    shown = subprocess.run(["git", "show", f"HEAD:{name}"], capture_output=True, text=True)
    old = set(shown.stdout.split()) if shown.returncode == 0 else set()
    return f"| {name} | {len(new)} | {len(new - old)} | {len(old - new)} |"

def main():
    env = os.environ
    finished = datetime.now(timezone.utc)
    started = datetime.fromisoformat(env["JOB_STARTED"]) if env.get("JOB_STARTED") else finished
    first = env.get("FIRST_OUTCOME", "")
    retry = env.get("RETRY_OUTCOME", "")
    event = env.get("GITHUB_EVENT_NAME", "")
    run_url = "{}/{}/actions/runs/{}".format(
        env.get("GITHUB_SERVER_URL", ""), env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_RUN_ID", ""))
    seconds = int((finished - started).total_seconds())
    log_dir = Path(env.get("RUNNER_TEMP", "."))

    lines = [
        "# ASN download status",
        "",
        "Replaced automatically every time the job runs.",
        "",
        "| Detail | Value |",
        "|---|---|",
        f"| Result | {describe_result(first, retry)} |",
        f"| Started | {local_time(started)} |",
        f"| Finished | {local_time(finished)} |",
        f"| Duration | {seconds // 60}m {seconds % 60}s |",
        f"| Trigger | {TRIGGERS.get(event, event)} |",
        f"| ASNs | {read_asns()} |",
        f"| Full log | [Run {env.get('GITHUB_RUN_NUMBER', '')}]({run_url}) |",
        "",
        "## Lists",
        "",
        "| File | Ranges | Added | Removed |",
        "|---|---|---|---|",
        *(describe_list(name) for name in LISTS),
        "",
        "## Status messages",
    ]
    for title, log in (("First try", "first_try.log"), ("10-minute retry", "retry.log")):
        messages = read_messages(log_dir / log)
        if messages:
            lines += ["", f"**{title}**", "", "```text", *messages, "```"]
    if lines[-1] == "## Status messages":
        lines += ["", "The download script did not run. See the full log."]

    Path(STATUS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {STATUS_FILE}: {describe_result(first, retry)}")

if __name__ == "__main__":
    main()
