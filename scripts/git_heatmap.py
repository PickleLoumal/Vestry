#!/usr/bin/env python3
import datetime
import subprocess
import sys
from collections import Counter


def get_commits(author=None):
    """Get all commit dates from git log."""
    cmd = ["git", "log", "--format=%ai"]
    if author:
        cmd.append(f"--author={author}")

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        dates = []
        for line in result.stdout.strip().split("\n"):
            if line:
                # Parse ISO format "2023-10-27 10:00:00 +0800"
                dt = datetime.datetime.strptime(line.split()[0], "%Y-%m-%d")
                dates.append(dt.date())
        return dates
    except subprocess.CalledProcessError:
        print("Error: Not a git repository or git not found.")
        sys.exit(1)


def get_color(count, max_count):
    """Return ANSI color code based on commit count."""
    if count == 0:
        return "\033[90m"  # Dark Gray for 0

    # GitHub-like shades of green
    # Scale roughly: 1-2, 3-5, 6-9, 10+
    if max_count < 5:
        intensity = count / max_count
    else:
        intensity = count / (max_count * 0.8)  # Saturate a bit earlier

    if intensity < 0.25:
        return "\033[92m"  # Light Green
    elif intensity < 0.5:
        return "\033[32m"  # Green
    elif intensity < 0.75:
        return "\033[1;32m"  # Bold Green
    else:
        return "\033[1;37;42m"  # White on Green bg (Highest)


def print_heatmap(dates):
    if not dates:
        print("No commits found.")
        return

    counts = Counter(dates)
    if not counts:
        print("No commits found.")
        return

    max_count = max(counts.values())
    today = datetime.date.today()

    # Show last 52 weeks (approx 1 year)
    start_date = today - datetime.timedelta(days=365)
    # Adjust start_date to be a Sunday to align grid
    while start_date.weekday() != 6:  # 6 is Sunday
        start_date -= datetime.timedelta(days=1)

    # Prepare grid
    # Rows: 0=Sun, 1=Mon, ..., 6=Sat (Git uses Sun as start usually, but ISO is Mon=0)
    # GitHub uses Sun (0) at top? No, GitHub uses Sun at top usually.
    # Let's use Mon (0) - Sun (6) for standard ISO, or adjust to match visual preference.
    # Let's do Sun(0) to Sat(6).

    weeks = []
    current_week = []
    current_date = start_date

    # Generate dates until we cover today + buffer to finish the week
    while current_date <= today or current_date.weekday() != 6:
        current_week.append(current_date)
        if current_date.weekday() == 5:  # Saturday, end of week (if starting Sunday)
            # Wait, standard python weekday: Mon=0, Sun=6.
            # If we want Sun at top, row 0 is Sun.
            pass
        current_date += datetime.timedelta(days=1)

    # Easier approach: Matrix of 7 rows x N columns
    # Calculate number of weeks needed
    total_days = (today - start_date).days + 1

    print(f"\nGit Contribution Graph ({start_date} to {today})")
    print(f"Total commits: {len(dates)} | Max/day: {max_count}")
    print("-" * 60)

    # Symbol
    BLOCK = "■"
    RESET = "\033[0m"

    # We want columns to be weeks, rows to be days (Sun-Sat)
    # Python weekday(): Mon=0...Sun=6.
    # Mapping to 0=Sun, 1=Mon...6=Sat for display rows
    def get_display_row(date):
        # Transform Mon(0)..Sun(6) -> Sun(0), Mon(1)..Sat(6)
        wd = date.weekday()
        return (wd + 1) % 7

    # Pre-fill matrix
    # We need to determine week columns.
    # Start date is adjusted to Sunday?
    # Let's force start_date to be the Sunday before or equal to 1 year ago.

    # Re-calculate start to be Sunday
    start_date = today - datetime.timedelta(days=365)
    days_since_sunday = (start_date.weekday() + 1) % 7
    start_date -= datetime.timedelta(days=days_since_sunday)

    # Iterate day by day
    matrix = {}  # (row, col) -> count

    d = start_date
    col = 0
    while d <= today:
        row = get_display_row(d)
        count = counts.get(d, 0)
        matrix[(row, col)] = count

        if row == 6:  # Saturday, move to next col
            col += 1
        d += datetime.timedelta(days=1)

    total_cols = col + 1

    # Days labels
    day_labels = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

    for row in range(7):
        # Print label only for Mon, Wed, Fri to save space/match github
        label = day_labels[row] if row % 2 == 1 else "   "
        line = [f"{label} "]

        for c in range(total_cols):
            count = matrix.get((row, c), -1)
            if count == -1:  # Future/Past out of range
                char = " "
                color = RESET
            else:
                char = BLOCK
                color = get_color(count, max_count)

            line.append(f"{color}{char}{RESET}")

        print("".join(line))

    # Legend
    print(
        "\n"
        + " " * 4
        + "Less "
        + get_color(0, 10)
        + BLOCK
        + RESET
        + " "
        + get_color(2, 10)
        + BLOCK
        + RESET
        + " "
        + get_color(5, 10)
        + BLOCK
        + RESET
        + " "
        + get_color(8, 10)
        + BLOCK
        + RESET
        + " "
        + get_color(12, 10)
        + BLOCK
        + RESET
        + " More"
    )
    print()


if __name__ == "__main__":
    # Optional: pass author name as arg
    author = sys.argv[1] if len(sys.argv) > 1 else None
    dates = get_commits(author)
    print_heatmap(dates)
