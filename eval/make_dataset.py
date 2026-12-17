"""Build the evaluation dataset: screenshots paired with the note that belongs to each.

Two sources, same output format (a folder with items.jsonl + images/):

    python eval/make_dataset.py                       # synthetic screenshots, known content
    python eval/make_dataset.py --from-db PATH.db     # real captures from an EssentialSpace database

Synthetic: 40 screenshot-like images in 8 kinds (code editor, terminal, email, checklist,
table, chart, chat, article), 5 of each, every one with its own content and a reference
note describing it. Items of the same kind look alike, so they are the hard negatives
for the matcher: telling two code editors apart takes reading them.

items.jsonl, one item per line:
    {"id": "code-1", "kind": "code", "image": "images/code-1.png",
     "user_note": "...", "note": "..."}
"""
from __future__ import annotations

import argparse
import io
import json
import sqlite3
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "data" / "synthetic"
SIZE = (1920, 1080)

# ---------------------------------------------------------------------------------------------
# Fonts: common Linux paths first, then Pillow's built-in font (works anywhere, just plainer).

_SANS = ["/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "C:/Windows/Fonts/arial.ttf", "/System/Library/Fonts/Helvetica.ttc"]
_SANS_BOLD = ["/usr/share/fonts/liberation-sans-fonts/LiberationSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
              "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "C:/Windows/Fonts/arialbd.ttf"] + _SANS
_MONO = ["/usr/share/fonts/google-noto/NotoSansMono-Regular.ttf",
         "/usr/share/fonts/liberation-mono-fonts/LiberationMono-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
         "/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
         "C:/Windows/Fonts/consola.ttf", "/System/Library/Fonts/Menlo.ttc"]


def _font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def sans(size: int):
    return _font(_SANS, size)


def bold(size: int):
    return _font(_SANS_BOLD, size)


def mono(size: int):
    return _font(_MONO, size)


# ---------------------------------------------------------------------------------------------
# Content. Each item: kind, title (window title), kind-specific fields, user_note, note.

ITEMS: list[dict] = [
    # --- code editor ------------------------------------------------------------------------
    dict(kind="code", title="fibonacci.py — Visual Studio Code", lines=[
        "def fibonacci(n: int) -> int:",
        "    \"\"\"Return the n-th Fibonacci number.\"\"\"",
        "    a, b = 0, 1",
        "    for _ in range(n):",
        "        a, b = b, a + b",
        "    return a",
        "",
        "if __name__ == \"__main__\":",
        "    print([fibonacci(i) for i in range(10)])"],
        user_note="iterative version, check it",
        note="# Fibonacci function in Python\n- `fibonacci(n)` returns the n-th Fibonacci number iteratively "
             "with two variables a and b.\n- The main block prints the first ten numbers.\n- File fibonacci.py "
             "open in VS Code."),
    dict(kind="code", title="server.js — Visual Studio Code", lines=[
        "const express = require('express');",
        "const app = express();",
        "",
        "app.get('/api/users', async (req, res) => {",
        "  const users = await db.query('SELECT * FROM users');",
        "  res.json(users);",
        "});",
        "",
        "app.listen(3000, () => console.log('Listening on 3000'));"],
        user_note="endpoint for users",
        note="# Express server in JavaScript\n- server.js defines a GET /api/users endpoint that queries the "
             "users table and returns JSON.\n- The app listens on port 3000."),
    dict(kind="code", title="schema.sql — DataGrip", lines=[
        "CREATE TABLE orders (",
        "    id          SERIAL PRIMARY KEY,",
        "    customer_id INTEGER REFERENCES customers(id),",
        "    total       NUMERIC(10, 2) NOT NULL,",
        "    created_at  TIMESTAMP DEFAULT now()",
        ");",
        "",
        "CREATE INDEX idx_orders_customer ON orders (customer_id);"],
        user_note="orders table design",
        note="# SQL schema: orders table\n- Columns: id (serial primary key), customer_id referencing customers, "
             "total numeric, created_at timestamp.\n- An index on customer_id."),
    dict(kind="code", title="Button.tsx — WebStorm", lines=[
        "type ButtonProps = { label: string; onClick: () => void };",
        "",
        "export function Button({ label, onClick }: ButtonProps) {",
        "  return (",
        "    <button className=\"btn-primary\" onClick={onClick}>",
        "      {label}",
        "    </button>",
        "  );",
        "}"],
        user_note="reusable button component",
        note="# React Button component (TypeScript)\n- Button.tsx exports a Button taking label and onClick props.\n"
             "- Renders a button with class btn-primary."),
    dict(kind="code", title="main.rs — RustRover", lines=[
        "use std::collections::HashMap;",
        "",
        "fn word_count(text: &str) -> HashMap<&str, usize> {",
        "    let mut counts = HashMap::new();",
        "    for word in text.split_whitespace() {",
        "        *counts.entry(word).or_insert(0) += 1;",
        "    }",
        "    counts",
        "}"],
        user_note="rust word counter",
        note="# Rust word count function\n- main.rs: `word_count` splits text on whitespace and counts each word "
             "in a HashMap."),
    # --- terminal ---------------------------------------------------------------------------
    dict(kind="terminal", title="Terminal — bash", lines=[
        "$ git status",
        "On branch feature/login",
        "Changes not staged for commit:",
        "        modified:   src/auth/login.py",
        "        modified:   tests/test_login.py",
        "",
        "Untracked files:",
        "        src/auth/tokens.py",
        "$"],
        user_note="uncommitted login work",
        note="# Git status on feature/login\n- Modified: src/auth/login.py and tests/test_login.py.\n"
             "- Untracked: src/auth/tokens.py."),
    dict(kind="terminal", title="Terminal — pytest", lines=[
        "$ pytest -q",
        "........F...",
        "=================== FAILURES ===================",
        "___________ test_parse_date_iso ___________",
        "    assert parse_date('2024-02-30') is None",
        "E   ValueError: day is out of range for month",
        "",
        "1 failed, 11 passed in 0.84s",
        "$"],
        user_note="fix this test",
        note="# Failing pytest run\n- 1 failed, 11 passed.\n- test_parse_date_iso fails: parse_date('2024-02-30') "
             "raises ValueError (day out of range) instead of returning None."),
    dict(kind="terminal", title="Terminal — docker", lines=[
        "$ docker ps",
        "CONTAINER ID   IMAGE           STATUS          PORTS",
        "3f2a91c0d1e2   postgres:16     Up 2 hours      0.0.0.0:5432->5432/tcp",
        "8b7c6d5e4f3a   redis:7         Up 2 hours      0.0.0.0:6379->6379/tcp",
        "a1b2c3d4e5f6   nginx:latest    Up 5 minutes    0.0.0.0:80->80/tcp",
        "$"],
        user_note="containers running",
        note="# Running Docker containers\n- postgres:16 on port 5432, redis:7 on 6379 (both up 2 hours).\n"
             "- nginx:latest on port 80, up 5 minutes."),
    dict(kind="terminal", title="Terminal — htop", lines=[
        "  CPU[||||||||||||||||||       62.3%]   Tasks: 214, 1 running",
        "  Mem[||||||||||||          9.1G/31.2G]  Load average: 2.14 1.87 1.55",
        "",
        "    PID USER      CPU%  MEM%  COMMAND",
        "   4121 piotr     48.0   6.2  ollama runner",
        "   2210 piotr     12.5   3.1  firefox",
        "   1874 piotr      4.2   1.0  plasmashell"],
        user_note="ollama eats cpu",
        note="# htop system monitor\n- CPU at 62%, memory 9.1 GB of 31.2 GB, load average 2.14.\n"
             "- Top process: ollama runner at 48% CPU, then firefox and plasmashell."),
    dict(kind="terminal", title="Terminal — pip", lines=[
        "$ pip install requests",
        "Collecting requests",
        "  Downloading requests-2.32.3-py3-none-any.whl (64 kB)",
        "Collecting urllib3<3,>=1.21.1",
        "  Downloading urllib3-2.2.2-py3-none-any.whl (121 kB)",
        "Installing collected packages: urllib3, requests",
        "Successfully installed requests-2.32.3 urllib3-2.2.2",
        "$"],
        user_note="installed requests",
        note="# pip install requests\n- Installed requests 2.32.3 together with its dependency urllib3 2.2.2."),
    # --- email ------------------------------------------------------------------------------
    dict(kind="email", title="Inbox — Thunderbird", sender="Anna Kowalska", to="me",
         subject="Team meeting moved to Thursday",
         body="Hi all, the weekly team meeting is moved from Wednesday to Thursday at 10:00 in room 2.14. "
              "Please bring your sprint updates. Thanks, Anna",
         user_note="don't miss it",
         note="# Team meeting moved\n- From Anna Kowalska: the weekly meeting moves from Wednesday to "
              "Thursday 10:00, room 2.14.\n- Bring sprint updates."),
    dict(kind="email", title="Inbox — Gmail", sender="Booking Desk", to="me",
         subject="Your flight to Lisbon is confirmed",
         body="Booking reference K7QX2P. Flight TP1255 departs Warsaw on 14 March at 06:40 and arrives in "
              "Lisbon at 10:15. Check-in opens 24 hours before departure.",
         user_note="trip details",
         note="# Flight to Lisbon confirmed\n- Booking K7QX2P, flight TP1255.\n- Warsaw 14 March 06:40 → "
              "Lisbon 10:15.\n- Check-in opens 24 h before."),
    dict(kind="email", title="Inbox — Outlook", sender="Accounts Payable", to="me",
         subject="Invoice #4821 overdue",
         body="This is a reminder that invoice #4821 for 1,250.00 EUR was due on 30 November. "
              "Please arrange payment within 7 days to avoid a late fee.",
         user_note="pay this",
         note="# Overdue invoice #4821\n- 1,250.00 EUR, due 30 November.\n- Pay within 7 days to avoid a late fee."),
    dict(kind="email", title="Inbox — Thunderbird", sender="Dr. Nowak's Clinic", to="me",
         subject="Appointment reminder",
         body="You have a dental check-up on Monday 9 December at 15:30. Please arrive ten minutes early. "
              "Reply CANCEL to cancel.",
         user_note="dentist",
         note="# Dentist appointment reminder\n- Dental check-up Monday 9 December, 15:30.\n- Arrive ten minutes "
              "early."),
    dict(kind="email", title="Inbox — Gmail", sender="GitHub", to="me",
         subject="[EssentialSpace] Pull request #12 merged",
         body="Pull request #12 'Add tag filter to the notes list' was merged into main by c0pson. "
              "3 files changed, 87 additions, 12 deletions.",
         user_note="PR merged",
         note="# GitHub PR #12 merged\n- 'Add tag filter to the notes list' merged into main.\n"
              "- 3 files changed, 87 additions, 12 deletions."),
    # --- checklist --------------------------------------------------------------------------
    dict(kind="list", title="Shopping list — Notes", heading="Shopping list", entries=[
        (False, "Milk 2 L"), (True, "Bread"), (False, "Eggs x10"), (False, "Tomatoes"),
        (True, "Coffee beans"), (False, "Olive oil")],
        user_note="buy after work",
        note="# Shopping list\n- To buy: milk 2 L, eggs x10, tomatoes, olive oil.\n- Already done: bread, "
             "coffee beans."),
    dict(kind="list", title="Packing — Notes", heading="Packing for the mountains", entries=[
        (True, "Hiking boots"), (True, "Rain jacket"), (False, "Headlamp"), (False, "First aid kit"),
        (False, "Water bottle 1 L"), (True, "Map")],
        user_note="trip next week",
        note="# Packing list for the mountains\n- Still to pack: headlamp, first aid kit, water bottle.\n"
             "- Packed: hiking boots, rain jacket, map."),
    dict(kind="list", title="Sprint board — Todo", heading="Sprint 14 tasks", entries=[
        (True, "Fix login redirect"), (False, "Write API docs"), (False, "Add dark mode"),
        (True, "Update dependencies"), (False, "Release v1.3")],
        user_note="sprint status",
        note="# Sprint 14 tasks\n- Open: write API docs, add dark mode, release v1.3.\n- Done: fix login "
             "redirect, update dependencies."),
    dict(kind="list", title="Moving — Notes", heading="Moving checklist", entries=[
        (False, "Cancel internet contract"), (False, "Register new address"), (True, "Book moving van"),
        (False, "Pack the kitchen"), (False, "Transfer electricity")],
        user_note="moving house",
        note="# Moving checklist\n- To do: cancel internet, register new address, pack the kitchen, transfer "
             "electricity.\n- Done: moving van booked."),
    dict(kind="list", title="Reading — Notes", heading="Books to read", entries=[
        (True, "Dune — Frank Herbert"), (False, "The Pragmatic Programmer"), (False, "Sapiens"),
        (False, "Clean Architecture"), (True, "The Hobbit")],
        user_note="books",
        note="# Books to read\n- Still to read: The Pragmatic Programmer, Sapiens, Clean Architecture.\n"
             "- Finished: Dune, The Hobbit."),
    # --- table ------------------------------------------------------------------------------
    dict(kind="table", title="Budget.ods — LibreOffice Calc", header=["Category", "Planned", "Spent"], rows=[
        ["Rent", "2,400", "2,400"], ["Groceries", "900", "1,040"], ["Transport", "250", "180"],
        ["Utilities", "400", "365"], ["Entertainment", "300", "410"]],
        user_note="over budget again",
        note="# Monthly budget\n- Planned vs spent: rent 2,400/2,400, groceries 900/1,040, transport 250/180, "
             "utilities 400/365, entertainment 300/410.\n- Over budget on groceries and entertainment."),
    dict(kind="table", title="Grades.xlsx — Excel", header=["Course", "Credits", "Grade"], rows=[
        ["Linear Algebra", "6", "4.5"], ["Databases", "5", "5.0"], ["Operating Systems", "6", "4.0"],
        ["Statistics", "4", "3.5"], ["Machine Learning", "6", "5.0"]],
        user_note="semester grades",
        note="# Semester grades\n- Linear Algebra 4.5, Databases 5.0, Operating Systems 4.0, Statistics 3.5, "
             "Machine Learning 5.0.\n- Credits from 4 to 6 per course."),
    dict(kind="table", title="Inventory — Google Sheets", header=["Item", "SKU", "Stock"], rows=[
        ["USB-C cable", "CB-201", "142"], ["Laptop stand", "LS-110", "18"], ["Wireless mouse", "MS-330", "0"],
        ["Keyboard", "KB-512", "37"], ["Monitor arm", "MA-090", "5"]],
        user_note="restock",
        note="# Warehouse inventory\n- Wireless mouse (MS-330) out of stock; monitor arm only 5 left.\n"
             "- USB-C cable 142, keyboard 37, laptop stand 18."),
    dict(kind="table", title="Schedule — Calc", header=["Day", "Time", "Class"], rows=[
        ["Monday", "08:00", "Physics lecture"], ["Tuesday", "10:15", "Chemistry lab"],
        ["Wednesday", "12:00", "Math seminar"], ["Thursday", "14:30", "Programming"],
        ["Friday", "09:45", "English"]],
        user_note="class timetable",
        note="# Weekly class schedule\n- Monday 08:00 physics lecture, Tuesday 10:15 chemistry lab, Wednesday "
             "12:00 math seminar, Thursday 14:30 programming, Friday 09:45 English."),
    dict(kind="table", title="Benchmarks.csv — Calc", header=["Model", "Params", "Accuracy"], rows=[
        ["ResNet-18", "11M", "69.8%"], ["ResNet-50", "25M", "76.1%"], ["ViT-B/16", "86M", "81.1%"],
        ["EfficientNet-B0", "5M", "77.1%"], ["ConvNeXt-T", "28M", "82.1%"]],
        user_note="image models comparison",
        note="# Image classification benchmarks\n- Accuracy: ResNet-18 69.8%, ResNet-50 76.1%, ViT-B/16 81.1%, "
             "EfficientNet-B0 77.1%, ConvNeXt-T 82.1% (best).\n- Parameter counts from 5M to 86M."),
    # --- chart ------------------------------------------------------------------------------
    dict(kind="chart", title="Sales dashboard", heading="Quarterly revenue 2025 (k€)",
         bars=[("Q1", 120), ("Q2", 145), ("Q3", 98), ("Q4", 170)],
         user_note="Q3 dip",
         note="# Quarterly revenue 2025\n- Bar chart in k€: Q1 120, Q2 145, Q3 98, Q4 170.\n- Q3 is the low "
              "point, Q4 the highest."),
    dict(kind="chart", title="Website analytics", heading="Visitors per day",
         bars=[("Mon", 820), ("Tue", 760), ("Wed", 910), ("Thu", 1040), ("Fri", 680), ("Sat", 300), ("Sun", 260)],
         user_note="traffic pattern",
         note="# Website visitors per day\n- Peak on Thursday (1,040), lowest on Sunday (260).\n"
              "- Weekdays 680–1,040, weekend around 300."),
    dict(kind="chart", title="Weather", heading="Monthly rainfall in Kraków (mm)",
         bars=[("Jan", 35), ("Feb", 30), ("Mar", 38), ("Apr", 45), ("May", 80), ("Jun", 95)],
         user_note="rainy summer",
         note="# Monthly rainfall in Kraków\n- January to June in mm: 35, 30, 38, 45, 80, 95.\n"
              "- Rain rises sharply from May."),
    dict(kind="chart", title="Fitness app", heading="Steps this week (thousands)",
         bars=[("Mon", 6), ("Tue", 11), ("Wed", 4), ("Thu", 9), ("Fri", 12)],
         user_note="walk more on wednesdays",
         note="# Weekly steps\n- Thousands of steps: Monday 6, Tuesday 11, Wednesday 4, Thursday 9, Friday 12.\n"
              "- Wednesday is the weakest day."),
    dict(kind="chart", title="Survey results", heading="Favourite programming language",
         bars=[("Python", 42), ("JavaScript", 27), ("Rust", 14), ("Go", 9), ("C++", 8)],
         user_note="survey outcome",
         note="# Favourite programming language survey\n- Python 42%, JavaScript 27%, Rust 14%, Go 9%, C++ 8%."),
    # --- chat -------------------------------------------------------------------------------
    dict(kind="chat", title="Messages — Kasia", messages=[
        (False, "Are we still on for dinner tonight?"), (True, "Yes! 7pm at the Italian place?"),
        (False, "Perfect, I'll book a table for four"), (True, "Great, see you there")],
        user_note="dinner plans",
        note="# Dinner tonight with Kasia\n- 7 pm at the Italian place.\n- Kasia books a table for four."),
    dict(kind="chat", title="Slack — #backend", messages=[
        (False, "Deploy to production failed at the migration step"),
        (True, "Looks like the orders migration timed out"),
        (False, "Can you rerun it with a longer lock timeout?"), (True, "On it, will report back in 10 min")],
        user_note="prod incident",
        note="# Failed production deploy (#backend)\n- Deploy failed at the migration step; the orders migration "
             "timed out.\n- Plan: rerun with a longer lock timeout."),
    dict(kind="chat", title="Messages — Mom", messages=[
        (False, "Don't forget grandma's birthday on Sunday"), (True, "I won't! Should I bring a cake?"),
        (False, "Yes, chocolate please. Lunch is at 13:00")],
        user_note="birthday sunday",
        note="# Grandma's birthday on Sunday\n- Bring a chocolate cake.\n- Lunch at 13:00."),
    dict(kind="chat", title="Discord — study group", messages=[
        (False, "Exam is on 20 January, chapters 3 to 7"), (True, "Is the proof of theorem 5.2 included?"),
        (False, "Yes, and the past paper from 2023 is a good practice")],
        user_note="exam prep",
        note="# Exam information (study group)\n- Exam on 20 January covering chapters 3–7.\n- Theorem 5.2 proof "
             "included; practise with the 2023 past paper."),
    dict(kind="chat", title="Teams — Marek", messages=[
        (False, "Client wants the report by Friday noon"), (True, "Draft is 80% done"),
        (False, "Please add the cost breakdown table"), (True, "Will do, sending tomorrow")],
        user_note="report deadline",
        note="# Client report due Friday noon\n- Draft 80% done.\n- Add the cost breakdown table; send tomorrow."),
    # --- article ----------------------------------------------------------------------------
    dict(kind="article", title="Wikipedia — Firefox", heading="Photosynthesis",
         body="Photosynthesis is the process by which green plants convert light energy into chemical energy. "
              "Using sunlight, water and carbon dioxide, chloroplasts produce glucose and release oxygen. "
              "The light-dependent reactions take place in the thylakoid membranes, while the Calvin cycle "
              "runs in the stroma.",
         user_note="biology notes",
         note="# Photosynthesis\n- Plants convert light energy into chemical energy.\n- Inputs: sunlight, water, "
              "CO2; outputs: glucose and oxygen.\n- Light reactions in thylakoids, Calvin cycle in the stroma."),
    dict(kind="article", title="Recipe — Firefox", heading="Classic pancakes",
         body="Whisk 200 g flour, 2 eggs, 300 ml milk and a pinch of salt into a smooth batter. Rest it for "
              "15 minutes. Fry thin pancakes in a hot buttered pan for about one minute per side. Serve with "
              "jam or fresh fruit.",
         user_note="sunday breakfast",
         note="# Pancake recipe\n- Batter: 200 g flour, 2 eggs, 300 ml milk, pinch of salt; rest 15 min.\n"
              "- Fry about one minute per side; serve with jam or fruit."),
    dict(kind="article", title="News — Firefox", heading="City expands tram network",
         body="The city council approved a 12 km extension of the tram network to the northern districts. "
              "Construction starts in April and the first new line is planned to open in late 2027. "
              "The project costs 480 million and is co-funded by the EU.",
         user_note="new tram line",
         note="# Tram network extension\n- Council approved a 12 km extension to the northern districts.\n"
              "- Construction from April; first line late 2027.\n- Cost 480 million, EU co-funded."),
    dict(kind="article", title="Docs — Firefox", heading="Python virtual environments",
         body="A virtual environment isolates a project's packages. Create one with python -m venv .venv and "
              "activate it with source .venv/bin/activate. Packages installed with pip then go into the "
              "environment instead of the system Python.",
         user_note="venv how-to",
         note="# Python virtual environments\n- Isolate a project's packages.\n- Create: `python -m venv .venv`; "
              "activate: `source .venv/bin/activate`.\n- pip then installs into the environment."),
    dict(kind="article", title="Blog — Firefox", heading="Why sleep matters for learning",
         body="Studies show that sleep consolidates memories formed during the day. Students who slept eight "
              "hours after studying recalled 20 percent more than those who stayed awake. Deep sleep appears "
              "to replay and strengthen new connections.",
         user_note="study tip",
         note="# Sleep and learning\n- Sleep consolidates memories from the day.\n- Eight hours of sleep after "
              "studying: 20% better recall.\n- Deep sleep replays and strengthens new connections."),
]

# ---------------------------------------------------------------------------------------------
# Rendering

INK, MUTED, LINE = (32, 33, 36), (95, 99, 104), (218, 220, 224)
ACCENT = (37, 125, 224)


def _window(title: str, dark: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    """A desktop with one maximised window; returns the image, its drawer and the content top."""
    bg = (30, 30, 30) if dark else (255, 255, 255)
    image = Image.new("RGB", SIZE, bg)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, SIZE[0], 44], fill=(45, 45, 48) if dark else (236, 236, 236))
    for i, colour in enumerate([(237, 106, 94), (245, 191, 79), (98, 197, 84)]):
        draw.ellipse([18 + i * 26, 14, 34 + i * 26, 30], fill=colour)
    draw.text((SIZE[0] // 2, 22), title, font=sans(20), anchor="mm",
              fill=(200, 200, 200) if dark else MUTED)
    draw.rectangle([0, SIZE[1] - 40, SIZE[0], SIZE[1]], fill=(24, 24, 28))  # taskbar
    return image, draw, 44


def render_code(item):
    image, draw, top = _window(item["title"], dark=True)
    draw.rectangle([0, top, 60, SIZE[1] - 40], fill=(37, 37, 38))
    font = mono(30)
    for n, line in enumerate(item["lines"]):
        y = top + 40 + n * 46
        draw.text((48, y), str(n + 1), font=font, fill=(110, 118, 129), anchor="ra")
        keyword = line.lstrip().split(" ")[0] in {"def", "return", "for", "if", "const", "use", "fn", "let",
                                                  "export", "type", "CREATE", "app.get(", "app.listen("}
        draw.text((90, y), line, font=font, fill=(86, 156, 214) if keyword else (212, 212, 212))
    return image


def render_terminal(item):
    image, draw, top = _window(item["title"], dark=True)
    font = mono(28)
    for n, line in enumerate(item["lines"]):
        colour = (138, 226, 52) if line.startswith("$") else (230, 230, 230)
        if line.startswith("E ") or "FAIL" in line or "failed" in line:
            colour = (239, 83, 80)
        draw.text((40, top + 40 + n * 44), line, font=font, fill=colour)
    return image


def render_email(item):
    image, draw, top = _window(item["title"])
    draw.rectangle([0, top, 380, SIZE[1] - 40], fill=(246, 248, 252))
    for i, folder in enumerate(["Inbox", "Starred", "Sent", "Drafts", "Spam"]):
        draw.text((40, top + 40 + i * 50), folder, font=bold(26) if i == 0 else sans(26),
                  fill=INK if i == 0 else MUTED)
    x = 440
    draw.text((x, top + 50), item["subject"], font=bold(40), fill=INK)
    draw.text((x, top + 120), f"From: {item['sender']}", font=sans(26), fill=MUTED)
    draw.text((x, top + 160), f"To: {item['to']}", font=sans(26), fill=MUTED)
    draw.line([x, top + 215, SIZE[0] - 60, top + 215], fill=LINE, width=2)
    for n, line in enumerate(textwrap.wrap(item["body"], 80)):
        draw.text((x, top + 250 + n * 46), line, font=sans(30), fill=INK)
    return image


def render_list(item):
    image, draw, top = _window(item["title"])
    draw.text((160, top + 60), item["heading"], font=bold(48), fill=INK)
    for n, (done, text) in enumerate(item["entries"]):
        y = top + 160 + n * 80
        draw.rounded_rectangle([160, y, 202, y + 42], radius=6, outline=ACCENT, width=3,
                               fill=ACCENT if done else None)
        if done:
            draw.line([170, y + 22, 180, y + 32, 194, y + 12], fill="white", width=4)
        draw.text((230, y + 2), text, font=sans(34), fill=MUTED if done else INK)
        if done:
            w = draw.textlength(text, font=sans(34))
            draw.line([230, y + 22, 230 + w, y + 22], fill=MUTED, width=2)
    return image


def render_table(item):
    image, draw, top = _window(item["title"])
    x0, y0, col_w, row_h = 160, top + 120, 440, 70
    cols = len(item["header"])
    for c in range(cols):
        draw.text((x0 + c * col_w + 10, top + 60), chr(65 + c), font=sans(22), fill=MUTED)
    for r, row in enumerate([item["header"], *item["rows"]]):
        y = y0 + r * row_h
        if r == 0:
            draw.rectangle([x0, y, x0 + cols * col_w, y + row_h], fill=(232, 240, 254))
        for c, cell in enumerate(row):
            draw.rectangle([x0 + c * col_w, y, x0 + (c + 1) * col_w, y + row_h], outline=LINE, width=2)
            draw.text((x0 + c * col_w + 20, y + row_h // 2), cell, font=bold(30) if r == 0 else sans(30),
                      fill=INK, anchor="lm")
    return image


def render_chart(item):
    image, draw, top = _window(item["title"])
    draw.text((SIZE[0] // 2, top + 70), item["heading"], font=bold(44), fill=INK, anchor="mm")
    bars = item["bars"]
    left, right, base, height = 260, SIZE[0] - 260, SIZE[1] - 160, 640
    peak = max(v for _, v in bars)
    slot = (right - left) / len(bars)
    draw.line([left, base, right, base], fill=MUTED, width=2)
    for i, (label, value) in enumerate(bars):
        h = value / peak * height
        cx = left + slot * (i + 0.5)
        draw.rounded_rectangle([cx - slot * 0.3, base - h, cx + slot * 0.3, base], radius=6, fill=ACCENT)
        draw.text((cx, base - h - 14), str(value), font=sans(28), fill=INK, anchor="md")
        draw.text((cx, base + 16), label, font=sans(28), fill=MUTED, anchor="ma")
    return image


def render_chat(item):
    image, draw, top = _window(item["title"])
    draw.rectangle([0, top, 420, SIZE[1] - 40], fill=(245, 245, 247))
    draw.text((40, top + 40), item["title"].split("—")[-1].strip(), font=bold(30), fill=INK)
    font = sans(32)
    y = top + 80
    for mine, text in item["messages"]:
        lines = textwrap.wrap(text, 38)
        w = max(draw.textlength(line, font=font) for line in lines) + 60
        h = len(lines) * 44 + 36
        x = SIZE[0] - 80 - w if mine else 500
        draw.rounded_rectangle([x, y, x + w, y + h], radius=24, fill=ACCENT if mine else (233, 233, 235))
        for n, line in enumerate(lines):
            draw.text((x + 30, y + 18 + n * 44), line, font=font, fill="white" if mine else INK)
        y += h + 40
    return image


def render_article(item):
    image, draw, top = _window(item["title"])
    draw.rectangle([0, top, SIZE[0], top + 60], fill=(249, 249, 250))
    draw.rounded_rectangle([300, top + 12, SIZE[0] - 300, top + 48], radius=18, fill="white", outline=LINE)
    x = 360
    draw.text((x, top + 120), item["heading"], font=bold(60), fill=INK)
    draw.line([x, top + 210, SIZE[0] - 360, top + 210], fill=LINE, width=2)
    for n, line in enumerate(textwrap.wrap(item["body"], 72)):
        draw.text((x, top + 250 + n * 52), line, font=sans(34), fill=INK)
    return image


RENDERERS = {"code": render_code, "terminal": render_terminal, "email": render_email, "list": render_list,
             "table": render_table, "chart": render_chart, "chat": render_chat, "article": render_article}


# ---------------------------------------------------------------------------------------------

def build_synthetic(out: Path) -> int:
    (out / "images").mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    rows = []
    for item in ITEMS:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
        item_id = f"{item['kind']}-{counts[item['kind']]}"
        rel = f"images/{item_id}.png"
        RENDERERS[item["kind"]](item).save(out / rel)
        rows.append({"id": item_id, "kind": item["kind"], "image": rel,
                     "user_note": item["user_note"], "note": item["note"]})
    _write_items(out, rows)
    return len(rows)


def export_database(db_path: Path, out: Path) -> int:
    """Real captures: each stored screenshot with the note the app generated for it."""
    (out / "images").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    rows = []
    for note_id, user_input, note, tag, png in conn.execute(
            "SELECT id, user_input, note, tag, image FROM notes ORDER BY id"):
        rel = f"images/note-{note_id}.png"
        Image.open(io.BytesIO(png)).convert("RGB").save(out / rel)
        rows.append({"id": f"note-{note_id}", "kind": tag or "untagged", "image": rel,
                     "user_note": user_input, "note": note})
    conn.close()
    _write_items(out, rows)
    return len(rows)


def _write_items(out: Path, rows: list[dict]) -> None:
    with open(out / "items.jsonl", "w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help=f"output folder (default: {DEFAULT_OUT.relative_to(HERE.parent)}, "
                                                 "or eval/data/real for --from-db)")
    parser.add_argument("--from-db", type=Path, metavar="DB", help="export real captures from this database")
    args = parser.parse_args()
    if args.from_db:
        out = args.out or HERE / "data" / "real"
        n = export_database(args.from_db, out)
    else:
        out = args.out or DEFAULT_OUT
        n = build_synthetic(out)
    print(f"Wrote {n} items to {out}")


if __name__ == "__main__":
    main()
