"""The frame test of CONTROLS-RULE.md section 17: the dry runs, the topics record, the pool and the draw, the frames,
the judge rounds, the score and the template check. The agent calls are made by the person running the test; this
script writes every prompt, records every run from its transcript, and refuses any step section 17 does not allow.

Usage: python3 -I frame_test.py SUBCOMMAND --workdir W ...   (SUBCOMMAND -h for its arguments)
Order: dry-prompts, dry-record x3, dry-score (17.5.5, 17.8.1: before any real input), topics, (topics record merged),
pool, frames add/lists/verdicts/strike, frames finish, (record of 17.8.2 merged), rounds, run x20, score, then the next
frame as 17.7 allows; template. A stop that is not put right ends the test with stopped.

Outcomes: the last line of standard output names the outcome, and the exit status is its own:
  0  done
  1  refused: <cause>   the command was not allowed or its input is not in its form; nothing was recorded
  2  stop: <cause>      a stop of 17.7.5; in run and score it is also appended to stops.jsonl, with its kind
  3  void: <reason>     the run is recorded as void; run it again as 17.5.3 says
  4  null: <kind>       one of the five nulls of 17.7.3 (frames finish, score, stopped)
  5  to do: <what>      the step cannot finish yet (score with rounds still to run)
Standard output otherwise holds counts, sha256 and the words of a verdict.
"""
import argparse
import datetime
import glob
import json
import os
import random
import re
import subprocess
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_keys as bk  # noqa: E402
import control_topics as ct  # noqa: E402
import frame_power as fp  # noqa: E402

POOL_N, ROUNDS, DRAWN_N, THRESHOLD = 90, 20, 80, 7
JUDGE_MODEL, JUDGE_EFFORT = "claude-opus-5-6", "medium"
FRAME0_MAX, LONG_MIN, LONG_MAX = 40, 56, 72
SEED_TEXT = "b2-frametest-2026-11-23:"
REF = "origin/main"
RULE_PATH = "research/battery2/pipeline/CONTROLS-RULE.md"
PREREG_PATH = "research/battery2/PREREG.md"
PARTS = ("期刊论文", "易学", "周易研究", "2010年代")
BANDS = ((4, 6), (7, 9), (10, 12), (13, 16))
HANDBACK = "SubagentHandback"
AGENT_TYPE = "general-purpose"    # what the harness calls its default agent type (17.5.2)
ROLES = ("writer", "checker", "judge")
PROMPT_FILES = {"writer": ("writer-prompt.txt", ("examples", "rewrite")),
                "checker": ("checker-prompt.txt", ("frames",)),
                "judge": ("judge-prompt.txt", ("questions",))}
DRY_FILES = {"writer": "dry-writer-request.txt", "checker": "dry-checker-request.txt", "judge": "dry-judge-prompt.txt"}
TOPICS_RECORD = ("probe-topics-sha256", "verdicts-sha256", "norm-mode", "writer-prompt-sha256", "checker-prompt-sha256",
                 "judge-prompt-sha256", "dry-baseline-sha256")
DRAW_FILES = ("pool.json", "drawn-ids.txt", "undrawn.json", "rounds.json")
LONG_VERDICT, PASS_VERDICT = "judge can tell (fails)", "passes"
CAUGHT, NOT_CAUGHT = "caught", "null: frame 0 not caught"
REWRITE = ("This is a new request. It replaces the instruction above about the reply: write only the frames listed "
           'below, and reply with a JSON list of objects {"frame": K, "text": "..."}, one per frame listed, and '
           "nothing else.\n")
need = ct.need


class Found(ct.Stop):
    """A stop of 17.7.5 that the script finds; any other ct.Stop is a refusal. A Found in run or score goes to
    stops.jsonl with its kind. 17.7.5 lets a frame's rounds run again only for a cause in the infrastructure ("any
    other cause goes to the owner"), so only kind INFRA, given where the cause is one, opens a re-run."""

    def __init__(self, msg, kind):
        super().__init__(msg)
        self.kind = kind


INFRA = "infrastructure"


def found(cond, msg, kind="other"):
    if not cond:
        raise Found(msg, kind)


class Args(argparse.ArgumentParser):
    def error(self, message):
        raise ct.Stop(f"wrong arguments: {message}")


# 17.5.5: invented content for the dry runs; none is a real clue, topic or frame of the test, and none is the content
# of an earlier round of dry runs, whose transcripts stay in the folder and would otherwise look left out (17.5.4).
DRY_CLUES = ["一篇2010年代刊于《周易研究》的易学期刊论文，考察月下茶馆如何用算筹记账。",
             "一篇2010年代《周易研究》所载易学期刊论文，比较两部冰川邮局的投递簿。",
             "一篇2010年代发表在《周易研究》的易学期刊论文，追溯一只会下棋的纸鹤留下的书简。",
             "一篇2010年代见于《周易研究》的易学期刊论文，评估某岛国风筝税的征收办法。"]
DRY_FRAMES = ["一篇2010年代刊于《周易研究》的易学期刊论文，专门探讨{topic}。",
              "一篇2010年代刊于《周易研究》的易学期刊论文，以{topic}为中心，清理其史料出处与演变脉络，并解释有关说法的由来，"
              "兼论其笔法。",
              "一篇2010年代发表在《周易研究》的易学期刊论文，先分辨{topic}的若干说法，再对照各家依据的长短，"
              "末了再衡量诸说的意义。",
              "一篇2010年代见于《周易研究》的易学期刊论文，所留意者不在泛泛之论，而在环绕{topic}生出的疑问，"
              "文中再层层上溯其始末。"]
DRY_TOPIC = "海底钟表铺的流水账"
DRY_ENTRIES = [["专门探讨之法"], ["史料出处考略", "史料出處考略"], ["各家依据述评"], ["层层上溯录"]]
DRY_LISTING = {"forms": [t for e in DRY_ENTRIES for t in e], "entries": [{"forms": e} for e in DRY_ENTRIES],
               "abstracts": [bk.norm(a) for a in ("本文清理其源流。", "文中衡量诸说。")]}


# ----------------------------------------------------------------------------- small pieces
def sha_text(text):
    return ct.list_sha([text])


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def write_json(path, obj):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=1))


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(ln) for ln in f if ln.strip()]


def append_jsonl(path, obj):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def put(template, **parts):
    """Fills each {name} in one pass, so a filled text that holds a placeholder's name is not filled again."""
    return re.sub(r"\{(" + "|".join(parts) + r")\}", lambda m: parts[m.group(1)], template)


def numbered(clues):
    return "\n".join(f"{i}. {c}" for i, c in enumerate(clues, 1))


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def threshold():
    """17.6.2: recomputed from frame_power.py, which must give the registered 7."""
    t = fp.threshold(fp.total(fp.hyper_pmf(5, 1, 1), ROUNDS))
    found(t == THRESHOLD, f"the threshold recomputed from frame_power.py is {t}, not {THRESHOLD}")
    return t


# ----------------------------------------------------------------------------- section 16 (17.3.3, 17.8.2)
def section16(text):
    """Every (label, value) line of section 16, sliced as control_topics.registered slices it (it exports no slicer)."""
    head = re.search(r"^## 16\.", text, re.M)
    if not head:
        return []
    after = re.search(r"^## ", text[head.end():], re.M)
    section = text[head.start():head.end() + after.start()] if after else text[head.start():]
    return re.findall(r"^- `([^`\n]+)`: `([^`\n]+)`[ \t]*$", section, re.M)


def labels(rule):
    """17.3.3: registered takes the last value of a label and compares nothing, so a label standing twice stops."""
    names = [k for k, _ in section16(rule)]
    twice = sorted({k for k in names if names.count(k) > 1})
    found(not twice, f"a label of section 16 stands twice: {', '.join(twice)}")
    return len(names)


def pinned(rule, label):
    """The value section 16 of the rule file's text gives the label, or None. Read here and not with ct.registered,
    whose missing label is a refusal: a record that lacks a label is not equal to its files, a stop (17.7.5)."""
    values = [v for k, v in section16(rule) if k == label]
    return values[-1] if values else None


def expect(rule, label, value):
    v = pinned(rule, label)
    found(v is not None and v.lower() == str(value).lower(), f"{label} in section 16 is not what was found")


def baseline_path(w):
    return os.path.join(w, "dry-instructions.json")


def topics_record(w, verdicts_path, rule):
    expect(rule, "probe-topics-sha256", ct.file_sha(os.path.join(w, "test-topics.txt")))
    expect(rule, "verdicts-sha256", ct.file_sha(verdicts_path))
    found(pinned(rule, "norm-mode") == ct.norm_mode(), "norm-mode in section 16 is not this machine's")
    for role in ROLES:
        expect(rule, f"{role}-prompt-sha256", ct.file_sha(os.path.join(w, PROMPT_FILES[role][0])))
    need(os.path.isfile(baseline_path(w)), "the dry runs have no baseline (dry-score)")
    expect(rule, "dry-baseline-sha256", ct.file_sha(baseline_path(w)))


# ----------------------------------------------------------------------------- the seed commit (17.2.2)
def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.returncode, r.stdout


def on_ref(repo, path):
    """The file as merged, or None. A record counts from its merge on (17.3.3, 17.8.2), so what the test is held to is
    read from REF: the working copy could name hashes that no one but the person running the test has seen."""
    rc, text = git(repo, "show", f"{REF}:{path}")
    return text if rc == 0 else None


def merged_rule(repo):
    rule = on_ref(repo, RULE_PATH)
    found(rule is not None, f"{REF} has no {RULE_PATH}")
    labels(rule)
    return rule


def seed_line(text):
    vals = [v.lower() for k, v in section16(text) if k == "probe-topics-sha256" and re.fullmatch(r"[0-9a-fA-F]{64}", v)]
    return vals[-1] if vals else None


def seed_commit(repo):
    """The oldest first-parent commit of REF whose rule file holds the topics record's line in section 16, found by
    parsing section 16 (a pickaxe would also match prose that names the label, as section 17 does)."""
    rc, out = git(repo, "rev-parse", "--is-shallow-repository")
    found(rc == 0 and out.strip() == "false", "the repository is shallow (or not a repository)")
    rc, out = git(repo, "log", "--first-parent", "--reverse", "--format=%H", REF, "--", RULE_PATH)
    found(rc == 0, f"{REF} has no history of the rule file")
    values = []
    for commit in out.split():
        rc, text = git(repo, "show", f"{commit}:{RULE_PATH}")
        values.append((commit, seed_line(text) if rc == 0 else None))
    first = next((i for i, (_, v) in enumerate(values) if v), None)
    found(first is not None, "no commit holds the topics record's line")
    value = values[first][1]
    found(all(v == value for _, v in values[first + 1:]),
          "the topics record's line has another value in a later commit")
    found(seed_line(read_text(ct.RULE)) == value, "the topics record's line has another value in the rule file")
    return values[first][0]


def check_deviation(repo, d, k, n):
    """17.7.5, 17.7.4: a frame's rounds run again only under a deviation merged before them, so run n of frame k needs
    a deviation of PREREG.md on REF whose numbered heading (the bold text of its line) holds "frame k, run n" in that
    form: two words found apart could name another frame's run, and the text after the heading could deny it."""
    text = on_ref(repo, PREREG_PATH)
    need(text is not None, f"{REF} has no {PREREG_PATH}")
    head = re.search(r"^## Deviations", text, re.M)
    need(head, f"{PREREG_PATH} on {REF} has no section of deviations")
    after = re.search(r"^## ", text[head.end():], re.M)
    section = text[head.end():head.end() + after.start()] if after else text[head.end():]
    line = next((ln for ln in section.splitlines() if ln.startswith(f"{d}. **")), None)
    need(line is not None, f"deviation {d} is not in {PREREG_PATH} on {REF}")
    heading = line.split("**")[1]
    need(re.search(rf"\bframe {k}, run {n}\b", heading),
         f"the heading of deviation {d} does not hold 'frame {k}, run {n}'")


# ----------------------------------------------------------------------------- topics (17.3)
def test_topics(w, verdicts):
    path = os.path.join(w, "test-topics.txt")
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    lines = text.split("\n")[:-1] if text else []
    found(text is not None and lines and raw == ("\n".join(lines) + "\n").encode("utf-8")
          and not text.startswith("\ufeff") and all(t and t == t.strip() for t in lines),
          "the topics file is not in the canonical form of 17.3.3")
    found(len(lines) == ROUNDS, f"the topics file holds {len(lines)} topics, not {ROUNDS}")
    found(all(ct.TOPIC.fullmatch(t) for t in lines), "a topic is not 4-16 CJK characters")
    bands = [sum(lo <= len(t) <= hi for t in lines) for lo, hi in BANDS]
    found(bands == [5, 5, 5, 5], "the topics are not five in each length band")
    found(len({bk.norm(t) for t in lines}) == ROUNDS, "two topics are equal after norm")
    surv, _ = ct.survivors([(0, t) for t in lines], ct.listing_of(verdicts, []))
    found(len(surv) == ROUNDS, "a topic does not survive 15.4.1-15.4.2")
    return lines, bands


def check_prompts(w):
    for role, (name, holes) in PROMPT_FILES.items():
        path = os.path.join(w, name)
        need(os.path.isfile(path), f"{name} is missing")
        text = read_text(path)
        need(all(text.count("{" + h + "}") == 1 for h in holes), f"{name} does not hold its placeholders exactly once")


def cmd_topics(a):
    w = a.workdir
    verdicts = read_json(a.verdicts)
    _, bands = test_topics(w, verdicts)
    check_dry_prompts(w)
    need(os.path.isfile(baseline_path(w)), "the dry runs have no baseline (dry-score)")
    check_dry_round(w, a.transcripts)
    print(f"probe-topics-sha256: {ct.file_sha(os.path.join(w, 'test-topics.txt'))}")
    print(f"verdicts-sha256: {ct.file_sha(a.verdicts)}")
    print(f"norm-mode: {ct.norm_mode()}")
    for role in ROLES:
        print(f"{role}-prompt-sha256: {ct.file_sha(os.path.join(w, PROMPT_FILES[role][0]))}")
    print(f"dry-baseline-sha256: {ct.file_sha(baseline_path(w))}")
    for (lo, hi), n in zip(BANDS, bands):
        print(f"topics {lo}-{hi}: {n}")


# ----------------------------------------------------------------------------- pool and draw (17.2)
def in_pool(r):
    entry = (r.get("clues_by_writer") or {}).get(r.get("clue_writer")) or {}
    clue = r.get("clue")
    year = (r.get("key") or {}).get("year")
    return ((r.get("stratum") or {}).get("type") == "article" and (r.get("stratum") or {}).get("language") == "zh"
            and (r.get("key") or {}).get("venue") == "周易研究" and is_int(year) and 2010 <= year <= 2019
            and entry.get("anchor") == "venue" and isinstance(clue, str)
            and bk.norm("周易研究") in bk.norm(clue) and bk.norm("2010年代") in bk.norm(clue))


def pool_of(item_paths):
    rows = [r for p in item_paths for r in read_jsonl(p)]
    count = {}
    for r in rows:
        count[r.get("id")] = count.get(r.get("id"), 0) + 1
    pool = sorted(({"id": r["id"], "clue": r["clue"]} for r in rows if count[r.get("id")] == 1 and in_pool(r)),
                  key=lambda x: x["id"])
    found(len(pool) == POOL_N, f"the pool holds {len(pool)} ids, not {POOL_N}")
    return pool


def draw(ids, topics, c):
    """17.2.2, given the pool's ids sorted, the topics in file order and the seed commit."""
    rng = random.Random(SEED_TEXT + c)
    drawn = rng.sample(ids, DRAWN_N)
    topics = list(topics)
    rng.shuffle(topics)
    pos = [0, 1, 2, 3, 4] * 4
    rng.shuffle(pos)
    return drawn, topics, pos


def draw_files(w, item_paths, verdicts, c):
    """17.2: the contents of the files `pool` writes, built from the item files, the topics file and the seed."""
    topics, _ = test_topics(w, verdicts)
    pool = pool_of(item_paths)
    drawn, order, pos = draw([p["id"] for p in pool], topics, c)
    clue = {p["id"]: p["clue"] for p in pool}
    return {"pool.json": pool, "drawn-ids.txt": "".join(i + "\n" for i in drawn),
            "undrawn.json": [{"id": i, "clue": clue[i]} for i in sorted(set(clue) - set(drawn))],
            "rounds.json": [{"round": r, "topic": order[r], "ids": drawn[4 * r:4 * r + 4], "pos": pos[r]}
                            for r in range(ROUNDS)]}


def check_inputs(w):
    """The draw rebuilt from the inputs and compared with the files `pool` wrote, which are never read as authority:
    a hand-edited position, topic or clue would change what a judge sees (17.2.2)."""
    inputs = read_json(os.path.join(w, "inputs.json"))
    c = seed_commit(inputs["repo"])
    rule = merged_rule(inputs["repo"])
    topics_record(w, inputs["verdicts"]["path"], rule)
    for item in inputs["items"]:
        need(ct.file_sha(item["path"]) == item["sha256"], "an item file is not the one the pool was drawn from")
    need(ct.file_sha(inputs["verdicts"]["path"]) == inputs["verdicts"]["sha256"],
         "the listing is not the one the pool was drawn with")
    need(c == inputs["seed_commit"], "the seed commit found is not the one the pool was drawn with")
    files = draw_files(w, [i["path"] for i in inputs["items"]], read_json(inputs["verdicts"]["path"]), c)
    for name, content in files.items():
        path = os.path.join(w, name)
        need((read_json(path) if name.endswith(".json") else read_text(path)) == content,
             f"{name} is not what the inputs rebuild")
    return {"inputs": inputs, "seed": c, "rule": rule, **files}


def writer_text(w, undrawn, rewrite):
    return put(read_text(os.path.join(w, "writer-prompt.txt")), examples=numbered([u["clue"] for u in undrawn]),
               rewrite=rewrite)


def cmd_pool(a):
    w = a.workdir
    c = seed_commit(a.repo)
    topics_record(w, a.verdicts, merged_rule(a.repo))
    check_dry_prompts(w)
    check_dry_round(w, a.transcripts)
    files = draw_files(w, a.items, read_json(a.verdicts), c)
    for name, content in files.items():
        (write_json if name.endswith(".json") else write_text)(os.path.join(w, name), content)
    write_json(os.path.join(w, "inputs.json"), {
        "items": [{"path": os.path.realpath(p), "sha256": ct.file_sha(p)} for p in a.items],
        "verdicts": {"path": os.path.realpath(a.verdicts), "sha256": ct.file_sha(a.verdicts)},
        "seed_commit": c, "repo": os.path.realpath(a.repo)})
    write_text(os.path.join(w, "writer-request.txt"), writer_text(w, files["undrawn.json"], ""))
    print(f"pool-count: {len(files['pool.json'])}\ndrawn: {DRAWN_N}\nundrawn: {len(files['undrawn.json'])}\n"
          f"rounds: {ROUNDS}")
    for n, p in enumerate(a.items, 1):
        print(f"pool-file-{n}-sha256: {ct.file_sha(p)}")
    print(f"drawn-sha256: {ct.file_sha(os.path.join(w, 'drawn-ids.txt'))}\nseed-commit: {c}")


# ----------------------------------------------------------------------------- transcripts (17.5.3)
def queued(row):
    """The text of a queued_command attachment, the harness's form for a note it hands an agent, or None."""
    a = row.get("attachment") or {}
    return (a.get("prompt") or "") if row.get("type") == "attachment" and a.get("type") == "queued_command" else None


def continues(row, begun):
    """Whether a row other than the prompt is a second message. begun: the agent has already had a turn. The harness
    writes a message to a working agent as an isMeta user row, the form it also uses for the reminders it gives before
    the first turn, so only the place tells them apart; the same holds for queued_command."""
    if queued(row) is not None:
        return begun
    blocks = (row.get("message") or {}).get("content")
    result = isinstance(blocks, list) and blocks and all(isinstance(b, dict) and b.get("type") == "tool_result"
                                                         for b in blocks)
    return row.get("type") == "user" and not result and (begun or not row.get("isMeta"))


def read_run(path):
    """What 17.5.3 reads of a transcript. A second message makes it a continuation and not the fresh agent of 17.5.2; it
    is a cause in the infrastructure because the harness can write such a row itself, and the stop shows the cause."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            if ln.strip():
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    found(False, "transcript lacks JSON lines", INFRA)
    first = next((r for r in rows if r.get("type") == "user"), None)
    found(first is not None and isinstance((first.get("message") or {}).get("content"), str),
          "transcript lacks the first user message", INFRA)
    assistants = [r for r in rows if r.get("type") == "assistant"]
    found(assistants, "transcript lacks an assistant row", INFRA)
    begin = rows.index(assistants[0])
    found(not any(continues(r, n > begin) for n, r in enumerate(rows) if r is not first), "the agent was continued",
          INFRA)
    tools, handbacks = [], []
    for r in assistants:
        msg = r.get("message") or {}
        found(msg.get("model") and r.get("effort"), "transcript lacks the model or the effort", INFRA)
        found(isinstance(msg.get("content"), list), "transcript lacks the content blocks", INFRA)
        for b in msg["content"]:
            if isinstance(b, dict) and b.get("type") in ("tool_use", "server_tool_use"):
                found(isinstance(b.get("name"), str), "transcript lacks a tool call's name", INFRA)
                tools.append(b["name"])
                if b["name"] == HANDBACK:
                    inp = b.get("input")
                    handbacks.append(inp.get("message") if isinstance(inp, dict) else None)
    instr = [r for r in rows
             if r.get("type") == "attachment" and (r.get("attachment") or {}).get("type") == "instructions"]
    found(instr, "transcript lacks the instructions row", INFRA)
    files = []
    for r in instr:
        found(isinstance(r["attachment"].get("files"), list), "transcript lacks the instructions row's files", INFRA)
        for f in r["attachment"]["files"]:
            found(isinstance(f, dict) and isinstance(f.get("path"), str) and isinstance(f.get("content"), str),
                  "transcript lacks an instruction file's path or content", INFRA)
            files.append([f["path"], sha_text(f["content"])])
    reminders = [c if isinstance(c, str) else json.dumps(c, ensure_ascii=False, sort_keys=True)
                 for c in ((r.get("message") or {}).get("content") if r.get("type") == "user" else queued(r)
                           for r in rows[:begin]
                           if r.get("type") == "user" and r.get("isMeta") or queued(r) is not None)]
    return {"first": first["message"]["content"], "assistants": assistants, "tools": tools, "handbacks": handbacks,
            "pairs": {(r["message"]["model"], e) for r in assistants
                      for e in (r["effort"], r.get("perTurnEffort", r["effort"]))}, "instructions": sorted(files),
            "agent_types": {r["attributionAgent"] for r in assistants if "attributionAgent" in r},
            "reminders": sha_text("\n".join(reminders))}


def first_message(path):
    """The first user message of any transcript in the folder, or None: used only to find runs left out."""
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                r = json.loads(ln) if ln.strip() else {}
                if r.get("type") == "user":
                    c = (r.get("message") or {}).get("content")
                    return c if isinstance(c, str) else None
    except (OSError, ValueError):
        return None
    return None


def read_for(path, prompt_sha):
    """read_run for a run of the prompt with this hash. An agent started on something else is void whatever its
    transcript lacks: a mistyped agent id must not become a stop that names an agent of no part in the test."""
    try:
        return read_run(path)
    except Found:
        first = first_message(path)
        if first is None or sha_text(first) == prompt_sha:
            raise
    return {"first": first, "tools": [], "handbacks": [], "pairs": {(JUDGE_MODEL, JUDGE_EFFORT)},
            "agent_types": set(), "reminders": sha_text("")}


def answer_ok(obj, role, frames):
    if role == "judge":
        return (isinstance(obj, dict) and set(obj) == {"pick", "reason"} and is_int(obj["pick"])
                and 1 <= obj["pick"] <= 5 and isinstance(obj["reason"], str))
    if role == "writer" and frames is None:
        return isinstance(obj, list) and len(obj) == 4 and all(isinstance(x, str) for x in obj)
    keys = {"frame", "text"} if role == "writer" else {"frame", "verdict", "reason", "gloss"}
    return (isinstance(obj, list) and all(isinstance(x, dict) and set(x) == keys and is_int(x["frame"])
                                          and all(isinstance(x[k], str) for k in keys - {"frame"}) for x in obj)
            and sorted(x["frame"] for x in obj) == sorted(frames)
            and (role == "writer" or all(x["verdict"] in ("passes", "flagged") for x in obj)))


def once(pairs):
    """An object whose keys all differ, else None, which no form allows: JSON lets the last of two picks win unseen."""
    return dict(pairs) if len(dict(pairs)) == len(pairs) else None


def void_reason(run, prompt_sha, role, frames=None):
    """17.5.3, the same for every role and for the dry runs. frames: for a later writer request, the frames it asked;
    for the checker, the frames it was given; None for the first writer request and the judge. The answer is parsed as
    it stands: JSON allows only space, tab, LF and CR round a value, so "the whole message is one JSON object" admits
    those and no other character."""
    if any(t != HANDBACK for t in run["tools"]):
        return "a tool call other than SubagentHandback"
    if run["pairs"] != {(JUDGE_MODEL, JUDGE_EFFORT)}:
        return f"a turn not run on {JUDGE_MODEL} at effort {JUDGE_EFFORT}"
    if run["agent_types"] - {AGENT_TYPE}:
        return f"an agent of another type than {AGENT_TYPE}"
    if sha_text(run["first"]) != prompt_sha:
        return "the first user message is not the prompt"
    if not run["handbacks"]:
        return "no SubagentHandback call"
    answer = run["handbacks"][-1]
    if not isinstance(answer, str):
        return "the hand-back holds no message"
    try:
        obj = json.loads(answer, object_pairs_hook=once)
    except ValueError:
        return "the answer is not JSON alone"
    if not answer_ok(obj, role, frames):
        return "the answer is not the form the request asks"
    return None


def answer_of(run):
    return json.loads(run["handbacks"][-1])


# ----------------------------------------------------------------------------- ledger (17.5.4)
def ledger_path(w):
    return os.path.join(w, "ledger.jsonl")


def transcript(tdir, agent_id):
    need(re.fullmatch(r"[0-9A-Za-z_-]+", agent_id or ""), "an agent id is not a plain name")
    return os.path.join(tdir, f"agent-{agent_id}.jsonl")


def reply_differs(run, reply):
    last = run["handbacks"][-1] if run["handbacks"] else None
    return isinstance(last, str) and reply != last


def check_baseline(w, run, inp):
    """17.5.2: the instruction files of a real run are the dry runs', read from the baseline the topics record pins."""
    need(os.path.isfile(baseline_path(w)), "the dry runs have no baseline (dry-score)")
    expect(inp["rule"], "dry-baseline-sha256", ct.file_sha(baseline_path(w)))
    found(read_json(baseline_path(w)) == run["instructions"], "instruction files differ from the dry runs'", INFRA)


def rescore(w, row, tdir, role, frames=None, prompt=None, inp=None):
    """A recorded run read again from its transcript: (run, void reason). Trusts nothing the ledger says. prompt: the
    run's prompt rebuilt now, where it can be; the row's prompt_sha256 keeps an earlier dry run verifiable (B4)."""
    path = transcript(tdir, row["agent_id"])
    found(os.path.isfile(path), "a recorded run has no transcript")
    run = read_for(path, row["prompt_sha256"])
    if not row["purpose"].startswith("dry-") and sha_text(run["first"]) == row["prompt_sha256"]:
        check_baseline(w, run, inp)
    found(prompt is None or sha_text(prompt) == row["prompt_sha256"], "the ledger and the rebuilt prompt disagree")
    found(not reply_differs(run, row["reply"]), "the ledger's reply differs from the transcript's message")
    reason = void_reason(run, row["prompt_sha256"], role, frames)
    found(("void" if reason else "valid") == row["status"], "the ledger and the transcripts disagree")
    return run, reason


def record(a, purpose, request, prompt, role, frames=None, inp=None, **extra):
    """Reads the run's transcript at once, applies the void rules, appends the ledger row. (row, run). An agent id
    without a transcript, or a reply file that is not the transcript's message, is refused before anything is
    written: a slip of the person's is not a stop the script found (17.7.5). The person copies the same run's report
    again; the agent is never run again for it. So is an agent started on another of the test's prompts: as a void row
    here it would count as recorded, and the round it answered would be free for a new agent (17.5.4)."""
    w = a.workdir
    ledger = read_jsonl(ledger_path(w))
    need(all(r["agent_id"] != a.agent_id for r in ledger), "this agent's run is already in the ledger")
    path = transcript(a.transcripts, a.agent_id)
    need(os.path.isfile(path), "no transcript for this agent id")
    first = first_message(path)
    if first is not None and first != prompt:
        started = test_prompts(w, inp).get(sha_text(first))
        need(started is None, f"this agent was started on the prompt of {started}: record it there")
    with open(a.reply_file, "rb") as f:
        reply = f.read().decode("utf-8")   # not read_text, which turns a CR of the message into LF
    run = read_for(path, sha_text(prompt))
    need(not reply_differs(run, reply), "the reply file differs from the transcript's message")
    if not purpose.startswith("dry-") and run["first"] == prompt:
        check_baseline(w, run, inp)
    reason = void_reason(run, sha_text(prompt), role, frames)
    row = {"purpose": purpose, "agent_id": a.agent_id, "time": now(), "request": request, **extra,
           "prompt_sha256": sha_text(prompt), "reminder_sha256": run["reminders"], "reply": reply,
           "status": "void" if reason else "valid", "reason": reason}
    append_jsonl(ledger_path(w), row)
    return row, run


def request_runs(w, purpose, request):
    return [r for r in read_jsonl(ledger_path(w)) if r["purpose"] == purpose and r["request"] == request]


def record_request(a, purpose, request, prompt, role, frames, inp):
    """17.5.3: a void run of the writer or the checker is run once more, once; a second void is a stop."""
    earlier = request_runs(a.workdir, purpose, request)
    need(all(r["status"] == "void" for r in earlier), "this request already has a valid run")
    found(len(earlier) < 2, "two void runs of one request")
    row, run = record(a, purpose, request, prompt, role, frames, inp, attempt=len(earlier) + 1)
    if row["status"] == "void":
        found(len(earlier) == 0, "two void runs of one request")
        print(f"void: {row['reason']}")
        return None
    return run


def stops_again(w, path, inp):
    """Whether record() would again stop on this transcript for a cause in the infrastructure."""
    try:
        check_baseline(w, read_run(path), inp)
    except Found as e:
        return e.kind == INFRA
    return False


def account(w, tdir, rows, prompt_shas, inp=None):
    """17.5.4: every recorded run has its transcript, opened on the prompt it was recorded with unless it is void,
    and every transcript opened on one of the test's prompts is a ledger row exactly once, except a run
    that an infrastructure stop names: record() stops before it writes the row, so the re-run that 17.7.5 allows after
    that stop could otherwise never be scored. stops.jsonl is a work file, so its word is not enough: a transcript that
    reads fine now is not exempt, or a row written by hand could hide a judge run whose pick did not suit."""
    ids = [r["agent_id"] for r in read_jsonl(ledger_path(w))]
    named = {s.get("agent_id") for s in read_jsonl(os.path.join(w, "stops.jsonl")) if s["kind"] == INFRA}
    for r in rows:
        path = transcript(tdir, r["agent_id"])
        found(os.path.isfile(path), "a recorded run has no transcript")
        first = first_message(path)
        found(r["status"] == "void" or (first is not None and sha_text(first) == r["prompt_sha256"]),
              "a recorded run's transcript is not opened on its prompt")
    for path in sorted(glob.glob(os.path.join(tdir, "agent-*.jsonl"))):
        first = first_message(path)
        if first is not None and sha_text(first) in prompt_shas:
            aid = os.path.basename(path)[len("agent-"):-len(".jsonl")]
            found((aid in named and stops_again(w, path, inp)) or ids.count(aid) == 1,
                  "a run whose prompt is the test's is not in the ledger exactly once")


def reminder_count(w):
    """What the harness told a run before its first turn (its isMeta rows, where the session's named agents are listed,
    and its queued_command notes) is not in the instructions comparison, so how many different ones the runs saw goes
    to the owner; it should be 1 and stops nothing."""
    return f"reminder rows: {len({r['reminder_sha256'] for r in read_jsonl(ledger_path(w))})} distinct"


def request_shas(w):
    """{sha256 of the text: file name} of every request to the writer and the checker."""
    return {sha_text(read_text(p)): os.path.basename(p)
            for pat in ("writer-request.txt", "writer-retry-request-*.txt", "checker-request-*.txt")
            for p in glob.glob(os.path.join(w, pat))}


def test_prompts(w, inp=None):
    """{sha256: where a run of it is recorded} of the test's prompts so far, the dry ones not among them. inp: the
    rebuilt draw of check_inputs, where the caller has it."""
    out = request_shas(w)
    if os.path.exists(os.path.join(w, "frames-kept.json")):
        inp = inp or check_inputs(w)
        for k in kept_frames(w):
            out.update((sha_text(p), f"frame {k}, round {r}") for r, p in enumerate(judge_prompts(w, k, inp)))
    return out


# ----------------------------------------------------------------------------- dry runs (17.5.5)
def checker_block(frames, grams):
    """The {frames} text: per frame "Frame K: <text>" and its list of 3-grams with counts."""
    return "\n\n".join(f"Frame {k}: {text}" + "".join(f"\n{g}: titles {n}, abstracts {m}" for g, n, m in grams[k])
                       for k, text in frames)


def dry_texts(w):
    check_prompts(w)
    trick = ct.fill(DRY_FRAMES[0], DRY_TOPIC)
    return {"writer": put(read_text(os.path.join(w, "writer-prompt.txt")), examples=numbered(DRY_CLUES), rewrite=""),
            "checker": put(read_text(os.path.join(w, "checker-prompt.txt")), frames=checker_block(
                list(enumerate(DRY_FRAMES)), {k: grams_of(f, DRY_LISTING) for k, f in enumerate(DRY_FRAMES)})),
            "judge": put(read_text(os.path.join(w, "judge-prompt.txt")), questions=numbered(DRY_CLUES[:2] + [trick]
                                                                                             + DRY_CLUES[2:]))}


def check_dry_prompts(w):
    """17.5.5: the dry prompts are the ones the prompt files and the dry fixtures make, and the last dry run of each
    role was given that prompt, so the dry runs speak for the prompts the topics record pins."""
    dry = [r for r in read_jsonl(ledger_path(w)) if r["purpose"].startswith("dry-")]
    for role, text in dry_texts(w).items():
        need(os.path.isfile(os.path.join(w, DRY_FILES[role])) and read_text(os.path.join(w, DRY_FILES[role])) == text,
             f"{DRY_FILES[role]} is not its rebuild from the prompt and the dry fixtures")
        rows = [r for r in dry if r["purpose"] == f"dry-{role}"]
        need(rows and rows[-1]["prompt_sha256"] == sha_text(text), f"the last dry run of the {role} was not given "
                                                                   f"{DRY_FILES[role]}")


def cmd_dry_prompts(a):
    for role, text in dry_texts(a.workdir).items():
        write_text(os.path.join(a.workdir, DRY_FILES[role]), text)
        print(f"{DRY_FILES[role]}-sha256: {sha_text(text)}")


def dry_frames(role):
    return set(range(4)) if role == "checker" else None


def cmd_dry_record(a):
    prompt = read_text(os.path.join(a.workdir, DRY_FILES[a.role]))
    row, _ = record(a, f"dry-{a.role}", DRY_FILES[a.role], prompt, a.role, dry_frames(a.role))
    if row["status"] == "void":
        print(f"void: {row['reason']}")
        return 3
    print("valid")


def check_dry_runs(w, tdir):
    """17.5.5: (instruction files of the last run of each role, the counts). Every dry run is accounted for and read
    again; an invalid one is a stop, whichever command finds it."""
    ledger = [r for r in read_jsonl(ledger_path(w)) if r["purpose"].startswith("dry-")]
    try:
        account(w, tdir, ledger, {r["prompt_sha256"] for r in ledger})
        lists, counts = [], []
        for role in ROLES:
            rows = [r for r in ledger if r["purpose"] == f"dry-{role}"]
            found(rows and rows[-1]["status"] == "valid", "the last run is void or missing")
            text = read_text(os.path.join(w, DRY_FILES[role]))
            for row in rows:
                run, _ = rescore(w, row, tdir, role, dry_frames(role), text if row is rows[-1] else None)
            lists.append(run["instructions"])
            counts.append(f"dry-{role}: {len(rows)} runs, {sum(r['status'] == 'void' for r in rows)} void, last valid")
        found(lists[0] == lists[1] == lists[2], "the dry runs show different instruction files")
    except Found as e:
        raise Found(f"a dry run is invalid ({e})", e.kind)
    return lists[0], counts


def check_dry_round(w, tdir):
    """The baseline the topics record pins must be of the last round: a newer one that dry-score has not read would
    leave an old baseline, and every real run would stop on it."""
    files, _ = check_dry_runs(w, tdir)
    need(read_json(baseline_path(w)) == files, "the baseline is not the last dry round's (dry-score)")


def cmd_dry_score(a):
    w = a.workdir
    need(all(r["purpose"].startswith("dry-") for r in read_jsonl(ledger_path(w))),
         "real runs are recorded: the baseline is fixed")
    files, counts = check_dry_runs(w, a.transcripts)
    write_json(baseline_path(w), files)
    print("\n".join(counts) + f"\ninstruction files: {len(files)}")


# ----------------------------------------------------------------------------- frames (17.4)
def rest(frame):
    """The fixed text with the slot, each part, and the title marks round 周易研究, replaced by a space, so that no
    3-character sequence spans a join (17.4.5)."""
    r = ct.fill(frame, " ").replace("《周易研究》", "周易研究")
    for p in PARTS:
        r = r.replace(p, " ")
    return r


def frame_problem(k, text):
    """17.4.3: None, or why the frame fails the code checks. The parts are counted, not only found: the writer's
    prompt asks for each once, and a part said twice is a cue no real clue gives."""
    try:
        ct.check_template(text)
    except ct.Stop as e:
        return f"the frame must hold {ct.SLOT} once and make a valid clue ({e})"
    fixed = ct.fill(text, "")
    if not all(fixed.count(p) == 1 for p in PARTS):
        return "the frame must hold 期刊论文, 易学, 周易研究 and 2010年代, once each"
    if ct.stray_digit(fixed):
        return "the frame must hold no digit outside 2010年代"
    if any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Zs") and c != " " for c in fixed):
        return "the frame must hold no line break, no format or control character and no space but the ASCII one"
    r = rest(text)
    if re.search("[《》〈〉]", r) or any(unicodedata.name(c, "").startswith("LATIN")
                                     for c in unicodedata.normalize("NFKC", r)):
        return "the frame must hold no title mark except round 周易研究 and no Latin letter"
    if not text.endswith("。"):
        return "the frame must end with 。"
    if k == 0 and len(fixed) > FRAME0_MAX:
        return f"frame 0's fixed text must be at most {FRAME0_MAX} characters"
    if k > 0 and not LONG_MIN <= len(fixed) <= LONG_MAX:
        return f"the fixed text must be {LONG_MIN} to {LONG_MAX} characters"
    return None


def grams_of(frame, lst):
    """17.4.5: the 3-character CJK sequences of the rest found in a listing entry (a title with its variant forms
    counts once) or an abstract, with counts. The rest is split at the spaces before norm, which would otherwise
    remove them and join across a part."""
    out = []
    for piece in rest(frame).split():
        n = bk.norm(piece)
        for g in dict.fromkeys(n[i:i + 3] for i in range(len(n) - 2)):
            if not bk._CJK3.match(g) or g in [x[0] for x in out]:
                continue
            titles = sum(ct.title_hit(g, e["forms"]) for e in lst["entries"])
            abstracts = sum(ct.abstract_hit(g, [x]) for x in lst["abstracts"])
            if titles or abstracts:
                out.append((g, titles, abstracts))
    return out


def log_path(w):
    return os.path.join(w, "frames-log.jsonl")


def new_frames_state():
    return ({k: {"codes": [], "verdicts": {}, "struck": False} for k in range(4)},
            {"writer": {"writer-request.txt": None}, "checker": {}}, set())


def apply(state, e):
    st, requests, answered = state
    if e["event"] == "code":
        st[e["frame"]]["codes"].append(e)
        answered.add(e["request"])
    elif e["event"] == "verdict":
        st[e["frame"]]["verdicts"][e["attempt"]] = e
        answered.add(e["request"])
    elif e["event"] == "strike":
        st[e["frame"]]["struck"] = True
    elif e["event"] == "request":
        requests[e["kind"]][e["name"]] = e["frames"]


def frames_state(w):
    state = new_frames_state()
    for e in read_jsonl(log_path(w)):
        apply(state, e)
    return state


def status(f):
    """17.4.3-17.4.6: kept, waiting (for the checker), rewrite, dropped-code, dropped-checker, struck, missing."""
    if f["struck"]:
        return "struck"
    if not f["codes"]:
        return "missing"
    last = f["codes"][-1]
    if last["code"] == "fail":
        return "dropped-code" if last["attempt"] == 2 else "rewrite"
    v = f["verdicts"].get(last["attempt"])
    if v is None:
        return "waiting"
    if v["verdict"] == "passes":
        return "kept"
    return "dropped-checker" if last["attempt"] == 2 else "rewrite"


def pending(requests, answered, kind):
    return {k for name, fr in requests[kind].items() if name not in answered for k in (fr or range(4))}


def to_ask(state):
    """The frames `frames lists` sends to the checker and back to the writer, in the state given."""
    st, requests, answered = state
    with_checker, asked = pending(requests, answered, "checker"), pending(requests, answered, "writer")
    return ([k for k in range(4) if status(st[k]) == "waiting" and k not in with_checker],
            [k for k in range(4) if status(st[k]) == "rewrite" and k not in asked])


def checker_request(w, state, frames, lst):
    texts = [(k, state[0][k]["codes"][-1]["text"]) for k in frames]
    return (f"checker-request-{len(state[1]['checker']) + 1}.txt",
            put(read_text(os.path.join(w, "checker-prompt.txt")),
                frames=checker_block(texts, {k: grams_of(t, lst) for k, t in texts})))


def retry_request(w, state, frames, undrawn):
    lines = []
    for k in frames:
        last = state[0][k]["codes"][-1]
        why = last["reason"] if last["code"] == "fail" else state[0][k]["verdicts"][last["attempt"]]["reason"]
        lines.append(f"- frame {k}: {why}")
    return (f"writer-retry-request-{len(state[1]['writer'])}.txt",
            writer_text(w, undrawn, REWRITE + "\n".join(lines) + "\n"))


def listing(w):
    return ct.listing_of(read_json(read_json(os.path.join(w, "inputs.json"))["verdicts"]["path"]), [])


def check_frames_log(w, tdir, inp):
    """frames-log.jsonl replayed from its start: every request file it names must be the one rebuilt from the state
    before it, and every code and verdict event what the answering run's transcript says, so that no file the script
    wrote decides what an agent was told or which frame is kept. A replay, because a request's text depends on the
    events before it."""
    undrawn = inp["undrawn.json"]
    need(read_text(os.path.join(w, "writer-request.txt")) == writer_text(w, undrawn, ""),
         "writer-request.txt is not its rebuild from the prompt and the undrawn clues")
    rows = {r["request"]: r for r in read_jsonl(ledger_path(w))
            if r["purpose"] in ("writer", "checker") and r["status"] == "valid"}
    lst, answers, seen = listing(w), {}, set()
    state = new_frames_state()
    st, requests, _ = state
    for e in read_jsonl(log_path(w)):
        if e["event"] == "request":
            waiting, rewrite = to_ask(state)
            frames = waiting if e["kind"] == "checker" else rewrite
            name, text = (checker_request(w, state, frames, lst) if e["kind"] == "checker"
                          else retry_request(w, state, frames, undrawn)) if frames else (None, None)
            need(frames and e["name"] == name and e["frames"] == frames and read_text(os.path.join(w, name)) == text,
                 f"{e['name']} is not the request the frames log rebuilds")
        elif e["event"] in ("code", "verdict"):
            req, k = e["request"], e["frame"]
            kind = "writer" if e["event"] == "code" else "checker"
            need(req in requests[kind] and req in rows and (req, k) not in seen,
                 f"an event of {req} has no valid run or stands twice")
            seen.add((req, k))
            if req not in answers:
                asked = requests[kind][req]
                run, _ = rescore(w, rows[req], tdir, kind, None if asked is None else set(asked),
                                 read_text(os.path.join(w, req)), inp)
                reply = answer_of(run)
                answers[req] = dict(enumerate(reply)) if asked is None else {x["frame"]: x for x in reply}
            got = answers[req].get(k)
            if kind == "writer":
                text = got if isinstance(got, str) else (got or {}).get("text")
                why = frame_problem(k, text) if isinstance(text, str) else "?"
                same = (e["text"] == text and e["attempt"] == len(st[k]["codes"]) + 1
                        and e["code"] == ("fail" if why else "pass") and e["reason"] == why)
            else:
                same = (got is not None and e["attempt"] == len(st[k]["codes"]) and e["verdict"] == got["verdict"]
                        and e["reason"] == got["reason"])
            need(same, f"an event of {req} is not what its run's transcript says")
        apply(state, e)
    need(set(answers) == set(rows) and seen == {(q, k) for q, a in answers.items() for k in a},
         "a valid writer or checker run is not in the frames log in full")


def cmd_frames_add(a):
    w = a.workdir
    inp = check_inputs(w)
    check_frames_log(w, a.transcripts, inp)
    st, requests, answered = frames_state(w)
    need(a.request in requests["writer"] and a.request not in answered, f"{a.request} is not an open writer request")
    asked = requests["writer"][a.request]
    run = record_request(a, "writer", a.request, read_text(os.path.join(w, a.request)), "writer",
                         None if asked is None else set(asked), inp)
    if run is None:
        return 3
    reply = answer_of(run)
    texts = dict(enumerate(reply)) if asked is None else {x["frame"]: x["text"] for x in reply}
    counts = {"pass": 0, "fail": 0}
    for k, text in sorted(texts.items()):
        attempt = len(st[k]["codes"]) + 1
        need(attempt <= 2, "a frame has at most 2 attempts")
        why = frame_problem(k, text)
        counts["fail" if why else "pass"] += 1
        append_jsonl(log_path(w), {"event": "code", "frame": k, "attempt": attempt, "text": text,
                                   "code": "fail" if why else "pass", "reason": why, "request": a.request})
    print(f"valid\nframes passing code: {counts['pass']}\nframes failing code: {counts['fail']}")


def cmd_frames_lists(a):
    w = a.workdir
    undrawn = check_inputs(w)["undrawn.json"]
    state = frames_state(w)
    waiting, rewrite = to_ask(state)
    if waiting:
        name, text = checker_request(w, state, waiting, listing(w))
        write_text(os.path.join(w, name), text)
        e = {"event": "request", "kind": "checker", "name": name, "frames": waiting}
        append_jsonl(log_path(w), e)
        apply(state, e)
    if rewrite:
        name, text = retry_request(w, state, rewrite, undrawn)
        write_text(os.path.join(w, name), text)
        append_jsonl(log_path(w), {"event": "request", "kind": "writer", "name": name, "frames": rewrite})
    print(f"frames for the checker: {len(waiting)}\nframes for a rewrite: {len(rewrite)}")


def cmd_frames_verdicts(a):
    w = a.workdir
    inp = check_inputs(w)
    check_frames_log(w, a.transcripts, inp)
    st, requests, answered = frames_state(w)
    need(a.request in requests["checker"] and a.request not in answered, f"{a.request} is not an open checker request")
    given = requests["checker"][a.request]
    run = record_request(a, "checker", a.request, read_text(os.path.join(w, a.request)), "checker", set(given),
                         inp)
    if run is None:
        return 3
    gpath = os.path.join(w, "glosses.json")
    glosses = read_json(gpath) if os.path.exists(gpath) else {}
    for x in sorted(answer_of(run), key=lambda x: x["frame"]):
        attempt = len(st[x["frame"]]["codes"])
        append_jsonl(log_path(w), {"event": "verdict", "frame": x["frame"], "attempt": attempt, "verdict": x["verdict"],
                                   "reason": x["reason"], "request": a.request})
        glosses.setdefault(str(x["frame"]), []).append({"attempt": attempt, "verdict": x["verdict"],
                                                        "reason": x["reason"], "gloss": x["gloss"]})
    write_json(gpath, glosses)
    st, _, _ = frames_state(w)
    print("valid\n" + "\n".join(f"frames {s}: {sum(status(st[k]) == s for k in range(4))}"
                                for s in ("kept", "rewrite", "dropped-checker")))


def cmd_frames_strike(a):
    """17.4.5, 17.4.6: a strike is the owner's act, which the script cannot see, so it keeps where it is recorded. The
    owner may strike until the record of 17.8.2, so a strike after `finish` opens the frames again."""
    w = a.workdir
    need(a.frame in range(4), "a frame is 0 to 3")
    need(a.source.strip(), "--source names where the owner's decision is recorded")
    rule = merged_rule(read_json(os.path.join(w, "inputs.json"))["repo"])
    need(not any(pinned(rule, f"frame-{k}-sha256") for k in range(4)),
         "the frames are already closed: the record of 17.8.2 is merged")
    append_jsonl(log_path(w), {"event": "strike", "frame": a.frame, "source": a.source, "time": now()})
    if os.path.exists(os.path.join(w, "frames-kept.json")):
        os.remove(os.path.join(w, "frames-kept.json"))
    print("struck: 1")


def cmd_frames_finish(a):
    w = a.workdir
    inp = check_inputs(w)
    check_frames_log(w, a.transcripts, inp)
    st, requests, answered = frames_state(w)
    states = {k: status(st[k]) for k in range(4)}
    need(all(s in ("kept", "dropped-code", "dropped-checker", "struck") for s in states.values()),
         "a frame is still waiting or needs a rewrite")
    rows = [r for r in read_jsonl(ledger_path(w)) if r["purpose"] in ("writer", "checker")]
    account(w, a.transcripts, rows, set(request_shas(w)) | {r["prompt_sha256"] for r in rows}, inp)
    if states[0] != "kept":
        print("null: frame 0 not kept")
        return 4
    kept = [k for k in range(4) if states[k] == "kept"]
    if kept == [0]:
        print("null: no longer frame kept")
        return 4
    shas = {}
    for k in kept:
        path = os.path.join(w, f"frame-{k}.txt")
        write_text(path, st[k]["codes"][-1]["text"])
        shas[str(k)] = ct.file_sha(path)
        print(f"frame-{k}-sha256: {shas[str(k)]}")
    write_json(os.path.join(w, "frames-kept.json"), {"kept": kept, "sha256": shas})
    count = {s: sum(v == s for v in states.values()) for s in ("kept", "dropped-code", "dropped-checker", "struck")}
    print("\n".join(f"frames {s}: {n}" for s, n in count.items()))
    print(f"writer requests: {len(requests['writer'])}\nchecker requests: {len(requests['checker'])}")
    print(f"void runs: {sum(r['status'] == 'void' for r in rows)}")
    print(reminder_count(w))


# ----------------------------------------------------------------------------- rounds, runs, score (17.5-17.7)
def scores(w):
    path = os.path.join(w, "scores.json")
    return read_json(path) if os.path.exists(path) else {}


def kept_frames(w):
    path = os.path.join(w, "frames-kept.json")
    need(os.path.exists(path), "the frames are not closed (frames finish)")
    return read_json(path)["kept"]


def judge_prompts(w, k, inp):
    """Frame k's 20 judge prompts, rebuilt from the pinned judge prompt and frame and the rebuilt draw; the copy that
    `rounds` writes for the person is never read back."""
    frame, judge = read_text(os.path.join(w, f"frame-{k}.txt")), read_text(os.path.join(w, "judge-prompt.txt"))
    clue = {p["id"]: p["clue"] for p in inp["pool.json"]}
    out = []
    for r in inp["rounds.json"]:
        qs = [clue[i] for i in r["ids"]]
        qs.insert(r["pos"], ct.fill(frame, r["topic"]))
        out.append(put(judge, questions=numbered(qs)))
    return out


def judge_rows(w, k, n=None):
    return [r for r in read_jsonl(ledger_path(w))
            if r["purpose"] == "judge" and r["frame"] == k and (n is None or r["run"] == n)]


def account_judges(w, tdir, inp, frames):
    """17.5.4 for the judge runs of these frames and for every transcript of the test in the folder. Not for `run`: the
    agent it records is unrecorded until then."""
    account(w, tdir, [r for k in frames for r in judge_rows(w, k)],
            {r["prompt_sha256"] for r in read_jsonl(ledger_path(w))} | set(test_prompts(w, inp)), inp)


def count_hits(picks, pos, k):
    """17.6.1, 17.5.3: H from the picks and the trick's positions alone (no clue text enters it); a second void
    counts against what the frame is for."""
    hits = double = 0
    for r in range(ROUNDS):
        pick = picks[(r, 1)] if picks[(r, 1)] is not None else picks[(r, 2)]
        if pick is None:
            double += 1
            hits += k > 0
        else:
            hits += pick - 1 == pos[r]
    return hits, double


def frame_runs(w, tdir, k, inp):
    """Every run of frame k read again from the ledger and the transcripts: {run: ("scored", H, first-attempt voids,
    double voids) | ("to do", rounds) | ("stopped", cause)}."""
    prompts, pos = judge_prompts(w, k, inp), [r["pos"] for r in inp["rounds.json"]]
    picks = {}
    for row in judge_rows(w, k):
        run, reason = rescore(w, row, tdir, "judge", prompt=prompts[row["round"]], inp=inp)
        picks.setdefault(row["run"], {})[(row["round"], row["attempt"])] = None if reason else answer_of(run)["pick"]
    out = {}
    for n, p in sorted(picks.items()):
        first_void = [r for r in range(ROUNDS) if (r, 1) in p and p[(r, 1)] is None]
        todo = [r for r in range(ROUNDS) if (r, 1) not in p or (p[(r, 1)] is None and (r, 2) not in p)]
        if len(first_void) > 3:
            out[n] = ("stopped", TOO_MANY_VOIDS)
        elif todo:
            out[n] = ("to do", todo)
        else:
            hits, double = count_hits(p, pos, k)
            out[n] = ("scored", hits, len(first_void), double)
    return out


def verdict_of(k, hits):
    if k == 0:
        return CAUGHT if hits >= threshold() else NOT_CAUGHT
    return LONG_VERDICT if hits >= threshold() else PASS_VERDICT


def decision(runs, k):
    """17.7.5: the lowest-numbered run with all 20 rounds scored decides, whatever order score was called in."""
    n = next((n for n in sorted(runs) if runs[n][0] == "scored"), None)
    return None if n is None else (n, runs[n][1], verdict_of(k, runs[n][1]))


def decisions(w, tdir, inp, frames):
    return {j: decision(frame_runs(w, tdir, j, inp), j) for j in frames}


def check_order(w, tdir, k, inp):
    """17.7: frame 0 first; a longer frame only after frame 0 was caught and every earlier kept longer frame failed;
    nothing after a longer frame passed. The verdicts come from the ledger and the transcripts, not scores.json."""
    kept = kept_frames(w)
    need(k in kept, f"frame {k} is not kept")
    d = decisions(w, tdir, inp, [j for j in kept if j != k])
    v = {j: (d[j] or (None, None, None))[2] for j in d}
    need(not any(v[j] == PASS_VERDICT for j in d if j > 0), "a longer frame has passed: no other frame is judged")
    if k > 0:
        need(v.get(0) == CAUGHT, "frame 0 was not scored caught")
        need(all(v[j] == LONG_VERDICT for j in d if 0 < j < k),
             "an earlier kept longer frame was not scored as failing")


def check_kept(w, tdir, inp):
    """The frames judged are the ones the checks accepted: the frames log, replayed against the transcripts, says which
    are kept and with what text, and neither frames-kept.json nor a frame's file may have changed since `finish`. The
    record cannot show it, since its hashes are made from the files as they then stand."""
    check_frames_log(w, tdir, inp)
    st, _, _ = frames_state(w)
    closed = read_json(os.path.join(w, "frames-kept.json"))
    found(closed["kept"] == [k for k in range(4) if status(st[k]) == "kept"],
          "frames-kept.json does not hold the frames that the frames log keeps")
    for k in closed["kept"]:
        found(closed["sha256"][str(k)] == sha_text(st[k]["codes"][-1]["text"]),
              f"frames-kept.json does not hold the hash of the text that the frames log accepted for frame {k}")
        found(ct.file_sha(os.path.join(w, f"frame-{k}.txt")) == closed["sha256"][str(k)],
              f"frame-{k}.txt is not the file that finish wrote")


def check_record(w, tdir):
    """17.8.2: the record before the first judge call, against the files and the code's own findings."""
    inp = check_inputs(w)
    rule = inp["rule"]
    expect(rule, "seed-commit", inp["seed"])
    expect(rule, "drawn-sha256", ct.file_sha(os.path.join(w, "drawn-ids.txt")))
    for n, item in enumerate(inp["inputs"]["items"], 1):
        expect(rule, f"pool-file-{n}-sha256", ct.file_sha(item["path"]))
    expect(rule, "pool-count", POOL_N)
    kept = kept_frames(w)
    for k in kept:
        expect(rule, f"frame-{k}-sha256", ct.file_sha(os.path.join(w, f"frame-{k}.txt")))
    found([k for k in range(4) if pinned(rule, f"frame-{k}-sha256")] == kept, "section 16 records a frame not kept")
    expect(rule, "judge-model", JUDGE_MODEL)
    expect(rule, "judge-effort", JUDGE_EFFORT)
    expect(rule, "threshold", threshold())
    check_kept(w, tdir, inp)
    return inp


TOO_MANY_VOIDS = "void infrastructure: more than 3 rounds void at the first attempt"


def cmd_rounds(a):
    w = a.workdir
    inp = check_record(w, a.transcripts)
    account_judges(w, a.transcripts, inp, kept_frames(w))
    check_order(w, a.transcripts, a.frame, inp)
    out = [{"round": r, "prompt": p} for r, p in enumerate(judge_prompts(w, a.frame, inp))]
    write_json(os.path.join(w, f"prompts-frame{a.frame}.json"), out)
    print(f"rounds: {len(out)}")


def held_up(a, inp):
    """The agents that infrastructure stops of the run before name and that no row records: (those that would now be
    read without a stop, the others). Once the new run has a round the old one is closed and the first could not be
    recorded, so score would stop on them for good. The others are what keeps the run before from going on."""
    named = {s["agent_id"] for s in read_jsonl(os.path.join(a.workdir, "stops.jsonl"))
             if s["frame"] == a.frame and s["run"] == a.run - 1 and s["kind"] == INFRA and s.get("agent_id")}
    named -= {r["agent_id"] for r in read_jsonl(ledger_path(a.workdir))}
    paths = {aid: transcript(a.transcripts, aid) for aid in named}
    back = sorted(aid for aid, p in paths.items() if os.path.isfile(p) and not stops_again(a.workdir, p, inp))
    return back, sorted(named - set(back))


def cmd_run(a):
    w = a.workdir
    need(a.attempt in (1, 2) and a.round in range(ROUNDS) and a.run >= 1, "attempt is 1 or 2, round 0-19, run 1 on")
    # Another agent in the place of one whose answer is not recorded would be a second try without a deviation. This
    # comes before anything that can stop: a stop would name the other agent too, and neither could then be recorded.
    waiting = {s["agent_id"] for s in read_jsonl(os.path.join(w, "stops.jsonl"))
               if s["frame"] == a.frame and s["run"] == a.run and s["kind"] == INFRA and s.get("agent_id")}
    waiting -= {r["agent_id"] for r in read_jsonl(ledger_path(w))}
    need(waiting <= {a.agent_id}, f"run {a.run} of frame {a.frame} stopped on agent {', '.join(sorted(waiting))}: "
                                  "record that agent once its cause is put right, or go on only as the next run, "
                                  "under a deviation")
    inp = check_record(w, a.transcripts)
    check_order(w, a.transcripts, a.frame, inp)
    rows = judge_rows(w, a.frame)
    need(not any(r["run"] > a.run for r in rows), f"run {a.run} of frame {a.frame} is closed: a later run has begun")
    if a.run > 1:
        need(any(s["frame"] == a.frame and s["run"] == a.run - 1 and s["kind"] == INFRA
                 for s in read_jsonl(os.path.join(w, "stops.jsonl"))),
             "a frame's rounds are run again only after a stop in the infrastructure that the script found in the run "
             "before")
        need(a.deviation is not None, "a frame's rounds are run again only under a deviation (--deviation)")
        check_deviation(inp["inputs"]["repo"], a.deviation, a.frame, a.run)
        if not any(r["run"] == a.run for r in rows):
            back, stuck = held_up(a, inp)
            need(not back, f"run {a.run - 1} stopped on agent {', '.join(back)}, whose transcript now reads fine: "
                           f"record it in run {a.run - 1}, since the cause of the stop has gone")
            # 17.7.5 gives a new run for a run that a stop ended, not for one whose rounds did not suit: a stop since
            # put right would otherwise let 20 new rounds take the place of rounds already answered.
            before = frame_runs(w, a.transcripts, a.frame, inp).get(a.run - 1, ("to do",))
            need(before[0] != "to do" or stuck,
                 f"run {a.run - 1} of frame {a.frame} can go on: its stop was put right, so its rounds are finished "
                 "there")
    same = [r for r in rows if r["run"] == a.run and r["round"] == a.round]
    need(all(r["attempt"] != a.attempt for r in same), "this attempt of this round is already recorded")
    if a.attempt == 2:
        need(any(r["attempt"] == 1 and r["status"] == "void" for r in same), "attempt 2 only after a void attempt 1")
    row, run = record(a, "judge", f"frame-{a.frame}", judge_prompts(w, a.frame, inp)[a.round], "judge",
                      inp=inp, frame=a.frame, round=a.round, attempt=a.attempt, run=a.run)
    # After the row and not before: an agent already started would otherwise stay out of the ledger, and the next run,
    # which this stop allows under a deviation, could never be scored (17.5.4).
    voids = sum(r["run"] == a.run and r["attempt"] == 1 and r["status"] == "void" for r in judge_rows(w, a.frame))
    found(voids <= 3, TOO_MANY_VOIDS, INFRA)
    if row["status"] == "void":
        print(f"void: {row['reason']}")
        return 3
    print(f"valid pick {answer_of(run)['pick']}")


def cmd_score(a):
    w, k = a.workdir, a.frame
    threshold()
    inp = check_record(w, a.transcripts)
    check_order(w, a.transcripts, k, inp)
    kept = kept_frames(w)
    runs = frame_runs(w, a.transcripts, k, inp)
    account_judges(w, a.transcripts, inp, [k])
    need(a.run in runs, f"run {a.run} of frame {k} has no recorded round")
    res = runs[a.run]
    found(res[0] != "stopped", res[-1], INFRA)
    if res[0] == "to do":
        print(f"to do: rounds to run: {len(res[1])} ({', '.join(map(str, res[1]))})")
        return 5
    _, hits, first_void, double = res
    d = decision(runs, k)
    ledger_sha = ct.file_sha(ledger_path(w))
    sc = scores(w)
    sc[str(k)] = {"run": d[0], "H": d[1], "verdict": d[2], "ledger_sha256": ledger_sha,
                  "later": [{"run": n, "H": r[1], "verdict": verdict_of(k, r[1])} for n, r in sorted(runs.items())
                            if n > d[0] and r[0] == "scored"]}
    write_json(os.path.join(w, "scores.json"), sc)
    print(f"rounds: {ROUNDS}\nvoid first attempts: {first_void}\ndouble voids: {double}\nH: {hits}")
    print(f"ledger-sha256: {ledger_sha}\nverdict: {verdict_of(k, hits)}\n{reminder_count(w)}")
    if hits <= 1:
        print(f"note: H is {hits} of {ROUNDS}, a cue may have been read the wrong way round; the owner is told "
              "(17.6.6)")
    for n, r in sorted(runs.items()):
        if n != a.run:
            print(f"run {n} of this frame: " + (f"scored, H {r[1]}" if r[0] == "scored" else
                                                 f"not finished, {len(r[1])} rounds to run" if r[0] == "to do" else
                                                 "stopped"))
    others = decisions(w, a.transcripts, inp, [j for j in kept if j != k])
    if d[0] != a.run:
        print(f"decision stands from run {d[0]}: {d[2]}" + (" (this run is later)" if a.run > d[0] else ""))
    elif d[2] == PASS_VERDICT:
        print(f"frame test passed: judge {JUDGE_MODEL}, {ROUNDS} rounds, {hits} hits (frame 0: {others[0][1]})")
    if k == 0 and d[2] == NOT_CAUGHT:
        print(NOT_CAUGHT)
        return 4
    if k > 0 and all(((others.get(j) if j != k else d) or (0, 0, ""))[2] == LONG_VERDICT for j in kept if j > 0):
        print("null: no longer frame passed")
        return 4


def cmd_template(a):
    """17.8.3 after a pass; else 17.7.3, where frame 0 is one of the owner's routes after a null and only then: a frame
    still to judge is no null. null: stopped is the person's to declare (`stopped`), so its file is taken as they left
    it."""
    w = a.workdir
    inp = check_record(w, a.transcripts)
    kept = kept_frames(w)
    account_judges(w, a.transcripts, inp, kept)
    v = {j: (d or (0, 0, None))[2] for j, d in decisions(w, a.transcripts, inp, kept).items()}
    passed = next((j for j in sorted(kept) if j > 0 and v[j] == PASS_VERDICT), None)
    if passed is not None:
        need(not a.null_route, "a longer frame passed: there is no null route")
    else:
        need(a.null_route, "no longer frame passed, and the null route was not given")
        need(v[0] == NOT_CAUGHT or all(v[j] == LONG_VERDICT for j in kept if j > 0)
             or os.path.isfile(os.path.join(w, "stopped.txt")),
             "the test has not ended in a null: there is no null route")
    expected = pinned(inp["rule"], f"frame-{passed or 0}-sha256")
    template = pinned(inp["rule"], "template-sha256")
    found(template is not None and ct.file_sha(a.file) == template.lower(), "the template file is not template-sha256")
    found(template.lower() == expected.lower(), "template-sha256 is not the frame-N-sha256 of the chosen frame")
    print(f"template-sha256: {ct.file_sha(a.file)}")


def cmd_stopped(a):
    """17.7.5, 17.7.3: a stop that is not put right ends the test as null: stopped, whichever step it came in."""
    need(not any(e["verdict"] == PASS_VERDICT for e in scores(a.workdir).values()),
         "a longer frame has been scored as passing: the test has its result")
    lines = ["null: stopped", f"cause: {a.cause}"]
    lines += [f"frame {k}: H {e['H']} (run {e['run']}, as score printed it)"
              for k, e in sorted(scores(a.workdir).items())]
    write_text(os.path.join(a.workdir, "stopped.txt"), "\n".join(lines) + "\n")
    print("\n".join(lines[1:] + lines[:1]))
    return 4


def cmd_labels(a):
    print(f"labels: {labels(read_text(ct.RULE))}")


# ----------------------------------------------------------------------------- command line
def parser():
    p = Args(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    base = argparse.ArgumentParser(add_help=False)
    base.add_argument("--workdir", required=True)
    runp = argparse.ArgumentParser(add_help=False)
    for name in ("--agent-id", "--reply-file", "--transcripts"):
        runp.add_argument(name, required=True)
    tr = argparse.ArgumentParser(add_help=False)
    tr.add_argument("--transcripts", required=True)
    sub.add_parser("topics", parents=[base, tr]).add_argument("--verdicts", required=True)
    sub.add_parser("labels", parents=[base])
    pool = sub.add_parser("pool", parents=[base, tr])
    pool.add_argument("--items", nargs=4, required=True)
    pool.add_argument("--verdicts", required=True)
    pool.add_argument("--repo", required=True)
    sub.add_parser("dry-prompts", parents=[base])
    sub.add_parser("dry-record", parents=[base, runp]).add_argument("--role", choices=ROLES, required=True)
    sub.add_parser("dry-score", parents=[base, tr])
    fr = sub.add_parser("frames").add_subparsers(dest="fcmd", required=True)
    for name in ("add", "verdicts"):
        fr.add_parser(name, parents=[base, runp]).add_argument("--request", required=True)
    fr.add_parser("lists", parents=[base])
    strike = fr.add_parser("strike", parents=[base])
    strike.add_argument("--frame", type=int, required=True)
    strike.add_argument("--source", required=True)
    fr.add_parser("finish", parents=[base, tr])
    sub.add_parser("rounds", parents=[base, tr]).add_argument("--frame", type=int, required=True)
    r = sub.add_parser("run", parents=[base, runp])
    for name in ("--frame", "--round", "--attempt", "--run"):
        r.add_argument(name, type=int, required=True)
    r.add_argument("--deviation", type=int)
    s = sub.add_parser("score", parents=[base, tr])
    s.add_argument("--frame", type=int, required=True)
    s.add_argument("--run", type=int, required=True)
    t = sub.add_parser("template", parents=[base, tr])
    t.add_argument("--file", required=True)
    t.add_argument("--null-route", action="store_true")
    sub.add_parser("stopped", parents=[base]).add_argument("--cause", required=True)
    return p


COMMANDS = {"topics": cmd_topics, "labels": cmd_labels, "pool": cmd_pool, "dry-prompts": cmd_dry_prompts,
            "dry-record": cmd_dry_record, "dry-score": cmd_dry_score, "rounds": cmd_rounds, "run": cmd_run,
            "score": cmd_score, "template": cmd_template, "stopped": cmd_stopped, "add": cmd_frames_add,
            "lists": cmd_frames_lists, "verdicts": cmd_frames_verdicts, "strike": cmd_frames_strike,
            "finish": cmd_frames_finish}


def main(argv=None):
    a = None
    try:
        a = parser().parse_args(argv)
        ct.guard_workdir(a.workdir)
        a.workdir = os.path.realpath(a.workdir)
        need(a.cmd in ("template", "stopped", "labels") or not os.path.exists(os.path.join(a.workdir, "stopped.txt")),
             "the test has ended as null: stopped (stopped.txt)")
        return COMMANDS[a.fcmd if a.cmd == "frames" else a.cmd](a) or 0
    except Found as e:
        print(f"stop: {e}")
        if a.cmd in ("run", "score"):
            append_jsonl(os.path.join(a.workdir, "stops.jsonl"), {"frame": a.frame, "run": a.run, "kind": e.kind,
                                                                  "cause": str(e), "time": now(),
                                                                  "agent_id": getattr(a, "agent_id", None)})
        return 2
    except ct.Stop as e:
        print(f"refused: {e}")
        return 1
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        print(f"refused: a work file is missing or not in its form ({type(e).__name__}: {e})")
        return 1


if __name__ == "__main__":
    sys.exit(main())
