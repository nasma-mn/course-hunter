"""One silent quick check. Windows Task Scheduler runs it every 5 minutes with pythonw.

    pythonw quick_check.py AGENT_DIR [--silent]

Registers at once if a seat fits, like "hunter.py check", and shows a Windows notification only when
something happened. Each run adds a line to AGENT_DIR/quick_check.log.
"""

import argparse
import os
import subprocess
import traceback
from datetime import datetime
from pathlib import Path

import hunter
import memory as store

LOG_LINES = 600  # about two days
TOAST = r"""
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime]
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast duration="long"><visual><binding template="ToastGeneric"><text/><text/></binding></visual></toast>')
$lines = $xml.GetElementsByTagName('text')
$null = $lines.Item(0).AppendChild($xml.CreateTextNode($env:HUNTER_TITLE))
$null = $lines.Item(1).AppendChild($xml.CreateTextNode($env:HUNTER_TEXT))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def check(home):
    """Return (what to log, what to tell the student or None)."""
    asked = set()

    def action(hunt):
        asked.update(q["id"] for q in store.open_questions(hunt.memory))
        return hunt.run(daily=False)

    try:
        result = hunter.execute(home, action, wait_seconds=0)
    except hunter.Busy:
        return "skipped, another run is in progress", None
    actions = result.get("actions") or []
    questions = [q["text"] for q in result.get("open_questions") or [] if q["id"] not in asked]
    problems = [result["dashboard_error"]] if "dashboard_error" in result else []
    return " | ".join([result.get("state") or result["status"], *actions, *problems]), "\n".join(questions or actions) or None


def notify(text, title="צייד הקורסים"):
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TOAST], timeout=30,
                   env={**os.environ, "HUNTER_TITLE": title, "HUNTER_TEXT": text},
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True, capture_output=True)


def log(home, text):
    path = home / "quick_check.log"
    old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    store.write_atomic(path, "\n".join([*old, f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}"][-LOG_LINES:]) + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("home", type=Path)
    parser.add_argument("--silent", action="store_true", help="no Windows notification")
    args = parser.parse_args()
    try:
        line, news = check(args.home)
        log(args.home, line)
        if news and not args.silent:
            notify(news)
    except Exception as err:  # nobody sees a console here, so the log is the only place to say it
        log(args.home, f"ERROR {type(err).__name__}: {err} | {traceback.format_exc(limit=-1).splitlines()[1].strip()}")


if __name__ == "__main__":
    main()
