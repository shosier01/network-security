"""Write asn_download_list.md, a summary of the last two workflow runs.

Run by .github/workflows/sync-cidrs.yml after every run, pass or fail.
GitHub removes custom colors and borders from Markdown, so the table and the latest
run's messages are drawn as an image, app/asn_download_list.svg. Both files are replaced every time.

If a list changes a lot, or a network returns no ranges, this also writes an alert.
The workflow posts it as a GitHub issue, which GitHub emails to the repo owner.
"""
import json
import os
import re
import subprocess
import textwrap
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

# Paths are from the main folder, one level above this script
MAIN_FOLDER = Path(__file__).resolve().parent.parent
DOWNLOAD_SCRIPT = "app/update_cidrs.py"
LISTS = {"IPv4": "allowed_ipv4.txt", "IPv6": "allowed_ipv6.txt"}
STATUS_FILE = "asn_download_list.md"
TABLE_IMAGE = "app/asn_download_list.svg"
ALERT_PERCENT = 10  # Alert when more than this much of a list changes in one run
LOCAL_TZ = ZoneInfo("America/New_York")
TRIGGERS = {"schedule": "Scheduled", "workflow_dispatch": "Manual"}
TRACEBACK_NOISE = ("Traceback ", "The above exception", "During handling of")
RESULTS = {"passed": "Succeeded", "retried": "Passed on retry", "failed": "Failed", "not_started": "Failed"}
# The latest run's details are kept in a hidden comment so the next run can show them as the previous run
RUN_DATA = re.compile(r"^<!-- run-data (.*) -->$", re.M)

STYLE = """
  .page{fill:#ffffff;stroke:#d0d7de} .tile{fill:#f4f8fc;stroke:#dbe5ef} .head{fill:#e3ecf5}
  .stripe{fill:#f6f8fa} .latest{fill:#1f7ae0;fill-opacity:.07} .line{stroke:#d5dde6;stroke-dasharray:2 4}
  .rule{stroke:#1f7ae0;stroke-width:3} .rule2{stroke:#9fb0c3;stroke-width:3}
  text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif;fill:#1f2933}
  .muted{fill:#5b6b7c} .label{font-size:11px;font-weight:600;letter-spacing:.9px} .big{font-size:25px;font-weight:700}
  .mono{font-family:ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'DejaVu Sans Mono',monospace;font-size:13px}
  .track{stroke:#b9c7d6;stroke-width:2}
  .cell{font-size:14px} .strong{font-weight:600} .small{font-size:12px} .white{fill:#ffffff} .soft{fill:#d6e8f7}
  @media (prefers-color-scheme:dark){
    .page{fill:#0d1117;stroke:#30363d} .tile{fill:#161d27;stroke:#2b3644} .head{fill:#1d2836}
    .stripe{fill:#141a22} .latest{fill:#4c9bff;fill-opacity:.10} .line{stroke:#303a46}
    .track{stroke:#3d4c5e} .rule2{stroke:#56657a} text{fill:#e6edf3} .muted{fill:#9aa7b4} .white{fill:#ffffff} .soft{fill:#d6e8f7}
  }"""
COLORS = {"passed": "#1a9c55", "retried": "#c98a04", "failed": "#d3372f", "not_started": "#d3372f",
          "info": "#1f7ae0", "warning": "#c98a04"}
CHECK, CROSS = "M-4 0.5 L-1.2 3.3 L4.2 -3", "M-3.2 -3.2 L3.2 3.2 M3.2 -3.2 L-3.2 3.2"
MARKS = {"passed": CHECK, "retried": CHECK, "failed": CROSS, "not_started": CROSS,
         "info": "M-3.5 0 H3.5 M0.5 -3 L3.5 0 L0.5 3", "warning": "M0 -4.5 V0.8 M0 4.2 V4.3"}
MESSAGE_WIDTH = 80  # Characters that fit on one line of the messages panel
MAX_MESSAGES = 15  # Most messages drawn for each try; the full log has them all

def read_asns() -> list[str]:
    """Read the ASNs as text, so this still works if the download script is broken."""
    return re.findall(r'^\s*"(AS\d+)"', Path(DOWNLOAD_SCRIPT).read_text(encoding="utf-8"), re.M)

def read_messages(path: Path) -> list[str]:
    """Return the script's messages and errors, without traceback details."""
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [l for l in lines if l.strip() and not l[0].isspace() and not l.startswith(TRACEBACK_NOISE)]

def compare_list(name: str) -> list[int]:
    """Return the range count, plus ranges added and removed since the last commit."""
    path = Path(name)
    new = set(path.read_text().split()) if path.is_file() else set()
    shown = subprocess.run(["git", "show", f"HEAD:{name}"], capture_output=True, text=True)
    old = set(shown.stdout.split()) if shown.returncode == 0 else set()
    return [len(new), len(new - old), len(old - new)]

def find_alerts(run: dict) -> list[str]:
    """Return a sentence for each thing about this run that deserves an email."""
    if run["result"] not in ("passed", "retried"):
        return []  # A failed run leaves the lists alone
    alerts = []
    for label, (total, added, removed) in run["lists"].items():
        before = total - added + removed
        percent = 100 * (added + removed) / before if before else (100 if added else 0)
        if percent > ALERT_PERCENT:
            alerts.append(f"{label} list changed {percent:.0f}%: {before} ranges before, {total} now "
                          f"({added} added, {removed} removed)")
    for message in run["retry"] or run["first_try"]:
        if empty := re.match(r"(AS\d+): 0 ranges announced", message):
            alerts.append(f"{empty[1]} returned no ranges. Its number may be wrong, or the network may be retired")
    return alerts

def write_alert(run: dict, previous: dict | None, folder: Path):
    """Write the alert's title and text for the workflow to post, if there is a new one."""
    alerts = [alert for alert in run["alerts"] if alert not in (previous or {}).get("alerts", [])]
    test = os.environ.get("TEST_ALERT") == "true"
    if not alerts and not test:
        return
    title = f"ASN list alert: {re.split('[:.]', alerts[0])[0]}" if alerts else "ASN list alert: test"
    owner = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    page = "{}/{}/blob/main/{}".format(
        os.environ.get("GITHUB_SERVER_URL", ""), os.environ.get("GITHUB_REPOSITORY", ""), STATUS_FILE)
    lines = [f"@{owner} Run #{run['number']} needs a look:" if alerts else f"@{owner} This is a test alert. Nothing is wrong.", ""]
    lines += [f"- {alert}" for alert in alerts]
    if alerts:
        lines += ["", "The new lists are already saved. If you didn't expect this, check the network numbers in "
                  f"`{DOWNLOAD_SCRIPT}`. Close this issue when you're done."]
    lines += ["", f"[Run #{run['number']} log]({run['url']}) · [Status page]({page})"]
    (folder / "alert_title.txt").write_text(title + "\n", encoding="utf-8", newline="\n")
    (folder / "alert.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

def current_run() -> dict:
    env = os.environ
    first, retry = env.get("FIRST_OUTCOME", ""), env.get("RETRY_OUTCOME", "")
    if first == "success":
        result = "passed"
    elif retry == "success":
        result = "retried"
    else:
        result = "failed" if first == "failure" else "not_started"
    finished = datetime.now(timezone.utc).isoformat()
    event = env.get("GITHUB_EVENT_NAME", "")
    log_dir = Path(env.get("RUNNER_TEMP", "."))
    run = {
        "result": result,
        "started": env.get("JOB_STARTED") or finished,
        "finished": finished,
        "trigger": TRIGGERS.get(event, event),
        "number": env.get("GITHUB_RUN_NUMBER", ""),
        "url": "{}/{}/actions/runs/{}".format(
            env.get("GITHUB_SERVER_URL", ""), env.get("GITHUB_REPOSITORY", ""), env.get("GITHUB_RUN_ID", "")),
        "asns": read_asns(),
        "lists": {label: compare_list(name) for label, name in LISTS.items()},
        "first_try": read_messages(log_dir / "first_try.log"),
        "retry": read_messages(log_dir / "retry.log"),
    }
    run["alerts"] = find_alerts(run)
    return run

def previous_run() -> dict | None:
    """Return the run recorded in the existing status file, if there is one."""
    try:
        run = json.loads(RUN_DATA.search(Path(STATUS_FILE).read_text(encoding="utf-8")).group(1))
        table_cells(run)  # Ignore a record this version can't display
        message_lines(run)
        return run
    except (OSError, AttributeError, ValueError, KeyError, TypeError):
        return None

def local(moment: str) -> datetime:
    return datetime.fromisoformat(moment).astimezone(LOCAL_TZ)

def clock(moment: datetime, seconds: bool = False) -> str:
    return moment.strftime("%I:%M:%S %p" if seconds else "%I:%M %p").lstrip("0")

def describe_changes(added: int, removed: int) -> str:
    parts = [f"{count} {word}" for count, word in ((added, "added"), (removed, "removed")) if count]
    return ", ".join(parts) or "No change"

def table_cells(run: dict) -> list[str]:
    started, finished = local(run["started"]), local(run["finished"])
    minutes, seconds = divmod(int((finished - started).total_seconds()), 60)
    asns = ", ".join(run["asns"][:3]) + (f" +{len(run['asns']) - 3} more" if len(run["asns"]) > 3 else "")
    cells = [
        RESULTS[run["result"]],
        f"{started:%b} {started.day}, {started.year}, {clock(started, True)}",
        f"{finished:%b} {finished.day}, {finished.year}, {clock(finished, True)}",
        f"{minutes} min {seconds} sec" if minutes else f"{seconds} sec",
        run["trigger"],
        asns,
    ]
    for label in LISTS:
        total, added, removed = run["lists"][label]
        cells.append(f"{total} ranges · {describe_changes(added, removed).lower()}")
    return cells

def text(x: float, y: float, value: str, style: str, extra: str = "") -> str:
    return f'<text x="{x}" y="{y}" class="{style}" {extra}>{escape(value)}</text>'

def icon(x: float, y: float, kind: str) -> str:
    return (f'<g transform="translate({x} {y})"><circle r="9" fill="{COLORS[kind]}"/><path d="{MARKS[kind]}" '
            'fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></g>')

def timeline(run: dict) -> list[tuple[str, str, str]]:
    """Return the run's story from start to finish, as (kind, tag, message) steps."""
    steps = [("info", "START", f"{run['trigger']} run started at {clock(local(run['started']), True)}")]
    for tag, messages in (("FIRST TRY", run["first_try"]), ("RETRY", run["retry"])):
        if tag == "RETRY" and run["result"] in ("retried", "failed"):
            steps.append(("info", "WAIT", "Waited 10 minutes before trying again"))
        if len(messages) > MAX_MESSAGES:
            steps.append(("info", tag, f"{len(messages) - MAX_MESSAGES} earlier messages are in the full log"))
        for message in messages[-MAX_MESSAGES:]:
            if re.match(r"\w+(Error|Exception)\b", message):
                kind = "failed"
            elif re.search(r"attempt \d+ of \d+ failed", message):
                kind = "warning"
            elif re.match(r"AS\d+: 0 ranges announced", message):
                kind = "warning"
            else:
                kind = "passed" if message.startswith("Wrote ") else "info"
            steps.append((kind, tag, message))
    if run["result"] == "not_started":
        steps.append(("failed", "DOWNLOAD", "The download script did not run. See the full log."))
    changes = [f"{label}: {describe_changes(*counts[1:]).lower()}" for label, counts in run["lists"].items()]
    steps.append(("info", "LISTS", ", ".join(changes)))
    steps += [("warning", "ALERT", alert) for alert in run["alerts"]]
    cells = table_cells(run)
    steps.append((run["result"], "FINISH", f"{cells[0]} in {cells[3]}"))
    return steps

def draw_messages(run: dict, left: int, text_x: int, right: int, y: int) -> tuple[list[str], int]:
    """Draw the messages panel from y down, and return it with the y where it ends."""
    svg = [
        f'<rect x="{left}" y="{y}" width="{right - left}" height="24" class="head"/>',
        f'<path d="M{left} {y} H{right}" class="rule"/>',
        text(left + 14, y + 16, f"MESSAGES · RUN #{run['number']}", "label"),
    ]
    y += 24
    rows, dots = [], []
    for i, (kind, tag, message) in enumerate(timeline(run)):
        lines = textwrap.wrap(message, MESSAGE_WIDTH) or [""]
        height = 38 + 18 * (len(lines) - 1)
        if i % 2 == 0:
            svg.append(f'<rect x="{left}" y="{y}" width="{right - left}" height="{height}" class="stripe"/>')
        if i:
            rows.append(f'<path d="M{left} {y} H{right}" class="line"/>')
        rows.append(icon(left + 23, y + 19, kind))
        rows.append(f'<rect x="{left + 46}" y="{y + 9}" width="88" height="20" rx="10" fill="{COLORS[kind]}" fill-opacity=".16"/>')
        rows.append(text(left + 90, y + 23, tag, "label", 'text-anchor="middle" style="font-size:10px"'))
        rows += [text(text_x, y + 24 + 18 * n, line, "mono") for n, line in enumerate(lines)]
        dots.append(y + 19)
        y += height
    svg.append(f'<path d="M{left + 23} {dots[0]} V{dots[-1]}" class="track"/>')
    return svg + rows + [f'<path d="M{left} {y} H{right}" class="rule2" style="stroke-width:1.5"/>'], y

def draw_table(latest: dict, previous: dict | None) -> str:
    labels = ["Result", "Started", "Finished", "Duration", "Trigger", "Networks", *(f"{label} list" for label in LISTS)]
    left, mid, right, end = 24, 176, 516, 856  # Column edges
    top, row = 252, 40
    bottom = top + row * len(labels)
    messages, messages_end = draw_messages(latest, left, mid + 18, end, bottom + 24)
    height = messages_end + 48
    started = local(latest["started"])
    status = RESULTS[latest["result"]]
    tiles = [("LAST RUN", clock(started), f"{started:%a, %b} {started.day}, {started.year}", COLORS[latest["result"]])]
    for (label, color) in zip(LISTS, ("#1f7ae0", "#13a3a3")):
        total, added, removed = latest["lists"][label]
        tiles.append((f"{label.upper().replace('V', 'v')} RANGES", str(total), describe_changes(added, removed), color))
    tiles.append(("NETWORKS", str(len(latest["asns"])), "ASNs checked", "#7a5bd6"))

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 {height}" width="880" height="{height}" role="img">',
        f"<title>ASN download status: {status}</title>",
        f"<style>{STYLE}\n</style>",
        '<defs><linearGradient id="band" x1="0" x2="1"><stop offset="0" stop-color="#10294a"/>'
        '<stop offset=".6" stop-color="#1660a8"/><stop offset="1" stop-color="#118c95"/></linearGradient>'
        f'<clipPath id="round"><rect x="1" y="1" width="878" height="{height - 2}" rx="14"/></clipPath></defs>',
        f'<rect x="1" y="1" width="878" height="{height - 2}" rx="14" class="page"/>',
        '<g clip-path="url(#round)"><rect width="880" height="92" fill="url(#band)"/>'
        '<circle cx="800" cy="6" r="92" fill="#fff" fill-opacity=".05"/><circle cx="850" cy="80" r="70" fill="#fff" fill-opacity=".05"/></g>',
        '<path d="M45 24 L63 30 V46 C63 57 55 64 45 69 C35 64 27 57 27 46 V30 Z" fill="#fff" fill-opacity=".16" stroke="#fff" stroke-width="2"/>'
        '<path d="M37.500 46 L43 51.500 L53 40.500" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
        text(80, 43, "ASN Download Status", "white", 'font-size="24" font-weight="700"'),
        text(80, 66, "IP allowlists for UniFi security rules", "soft", 'font-size="14"'),
        f'<rect x="686" y="29" width="170" height="34" rx="17" fill="#fff"/>{icon(706, 46, latest["result"])}',
        f'<text x="724" y="51" font-size="14" font-weight="600" style="fill:#1f2933">{status}</text>',
    ]
    for i, (label, value, note, color) in enumerate(tiles):
        x = left + i * 212
        svg += [
            f'<rect x="{x}" y="112" width="196" height="100" rx="8" class="tile"/>'
            f'<path d="M{x + 8} 112 H{x + 188}" stroke="{color}" stroke-width="4" stroke-linecap="round"/>',
            text(x + 16, 140, label, "label muted"), text(x + 16, 171, value, "big"), text(x + 16, 195, note, "small muted"),
        ]

    svg.append(f'<rect x="{left}" y="{top - 24}" width="{end - left}" height="24" class="head"/>')
    for i in range(0, len(labels), 2):
        svg.append(f'<rect x="{left}" y="{top + i * row}" width="{end - left}" height="{row}" class="stripe"/>')
    svg += [
        f'<rect x="{mid}" y="{top - 24}" width="{right - mid}" height="{bottom - top + 24}" class="latest"/>',
        f'<path d="M{mid} {top - 24} H{right}" class="rule"/><path d="M{right} {top - 24} H{end}" class="rule2"/>',
        text(left + 14, top - 8, "DETAIL", "label muted"),
        text(mid + 18, top - 8, f"LATEST · RUN #{latest['number']}", "label"),
        text(right + 18, top - 8, f"PREVIOUS · RUN #{previous['number']}" if previous else "PREVIOUS", "label muted"),
    ]
    columns = [(mid + 18, latest, "cell strong")]
    if previous:
        columns.append((right + 18, previous, "cell"))
    else:
        svg.append(text((right + end) / 2, top + 3 * row + 25, "Appears after the next run", "cell muted", 'text-anchor="middle"'))
    for i, label in enumerate(labels):
        y = top + i * row
        if i:
            svg.append(f'<path d="M{left} {y} H{end}" class="line"/>')
        svg.append(text(left + 14, y + 25, label, "cell muted"))
    for x, run, style in columns:
        for i, value in enumerate(table_cells(run)):
            y = top + i * row
            if i == 0:
                svg.append(icon(x + 9, y + 20, run["result"]))
            svg.append(text(x + 26 if i == 0 else x, y + 25, value, style))
    svg += [
        f'<path d="M{left} {bottom} H{end}" class="rule2" style="stroke-width:1.5"/>',
        *messages,
        text(440, messages_end + 29, "Updated after every run · Times are Eastern", "small muted", 'text-anchor="middle"'),
        "</svg>",
    ]
    return "\n".join(svg) + "\n"

def problem_lines(run: dict) -> list[str]:
    """Return a colored callout if anything went wrong, or nothing for a clean run."""
    if run["alerts"]:
        return ["> [!WARNING]", *(f"> - {alert}" for alert in run["alerts"]), ""]
    if run["result"] == "passed":
        return []
    if run["result"] == "retried":
        return ["> [!WARNING]", "> The first try failed, but the retry 10 minutes later worked. The lists are current.", ""]
    if run["result"] == "failed":
        summary = "The first try and the 10-minute retry both failed."
    else:
        summary = "The job failed before the download started."
    if not any(added or removed for _, added, removed in run["lists"].values()):
        summary += " The lists were left unchanged."
    messages = run["retry"] or run["first_try"]
    return ["> [!CAUTION]", f"> **{summary}**", *([">", f"> `{messages[-1]}`"] if messages else []), ""]

def message_lines(run: dict) -> list[str]:
    lines = []
    for title, messages in (("First try", run["first_try"]), ("10-minute retry", run["retry"])):
        if messages:
            lines += [f"**{title}**", "", "```text", *messages, "```", ""]
    return lines or ["The download script reported nothing. See the full log.", ""]

def describe_run(run: dict) -> str:
    cells = table_cells(run)
    return f"Run {run['number']}: {cells[0]}, started {cells[1]} Eastern, {cells[6]} (IPv4), {cells[7]} (IPv6)"

def write_page(latest: dict, previous: dict | None) -> str:
    alt = "Latest. " + describe_run(latest) + (". Previous. " + describe_run(previous) if previous else "")
    data = json.dumps(latest).replace("-", "\\u002d").replace(">", "\\u003e")  # Can't end the comment early
    logs = [f"[Run #{run['number']} log]({run['url']})" for run in (latest, previous) if run]
    lists = [f"[{label} list]({name})" for label, name in LISTS.items()]
    lines = [
        f'<p align="center"><img src="{TABLE_IMAGE}" width="880" alt="{escape(alt)}"></p>',
        "",
        f'<div align="center">\n\n{" &nbsp;•&nbsp; ".join(logs + lists)}\n\n</div>',
        "",
        *problem_lines(latest),
    ]
    if previous:  # The latest run's messages are already in the image
        lines += [f"<details>\n<summary><b>Previous messages</b> (run #{previous['number']})</summary>\n<br>",
                  "", *message_lines(previous), "</details>", ""]
    lines.append(f"<!-- run-data {data} -->")
    return "\n".join(lines) + "\n"

def main():
    os.chdir(MAIN_FOLDER)
    latest, previous = current_run(), previous_run()
    Path(TABLE_IMAGE).write_text(draw_table(latest, previous), encoding="utf-8", newline="\n")
    Path(STATUS_FILE).write_text(write_page(latest, previous), encoding="utf-8", newline="\n")
    write_alert(latest, previous, Path(os.environ.get("RUNNER_TEMP", ".")))
    print(f"Wrote {STATUS_FILE} and {TABLE_IMAGE}: {RESULTS[latest['result']]}")

if __name__ == "__main__":
    main()
