"""Checks of frame_test.py (CONTROLS-RULE.md 17.8.5) on invented texts: no network, no private file.
Usage: python3 -I check_frame_test.py [PIPELINE_DIR]
PIPELINE_DIR holds frame_test.py and what it imports; the default is this file's folder. Give a folder holding a
broken copy to see the checks fail. Exit status 1 if one fails."""
import contextlib
import copy
import importlib.util
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile

d = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("frame_test_under_test", os.path.join(d, "frame_test.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
ct, bk = m.ct, m.bk
TMP = os.path.realpath(tempfile.mkdtemp(prefix="frametest-"))
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
RNG = random.Random("frame-test-fixtures")


def cjk(n):
    """Invented text: random ideographs, plainly no real topic or clue."""
    return "".join(chr(RNG.randrange(0x4E00, 0x9FA0)) for _ in range(n))


LENGTHS = [4, 5, 6, 4, 5, 7, 8, 9, 7, 8, 10, 11, 12, 10, 11, 13, 14, 15, 16, 13]
TOPICS = [cjk(n) for n in LENGTHS]
TOPICS_TEXT = "\n".join(TOPICS) + "\n"
FRAMES = ["一篇2010年代刊于《周易研究》的易学期刊论文，讨论{topic}。",
          "一篇2010年代刊于《周易研究》之中的易学期刊论文，以{topic}为对象，加以讨论，梳理其材料来源与前后变化，"
          "并说明相关说法如何形成。",
          "一篇2010年代刊于《周易研究》的易学期刊论文，先辨析{topic}的几种说法，再比较各说的依据与得失，"
          "最后评估诸说在后世的价值。",
          "一篇2010年代见于《周易研究》的易学期刊论文，所考察者并非泛论，而是围绕{topic}展开的问题，"
          "文中再逐层追溯其来龙去脉。"]
PROMPTS = {"writer-prompt.txt": "Invented writer prompt.\nExamples:\n{examples}\n{rewrite}End.\n",
           "checker-prompt.txt": "Invented checker prompt.\n{frames}\nEnd.\n",
           "judge-prompt.txt": "Invented judge prompt.\n{questions}\nEnd.\n"}
INSTR = [{"path": "/home/x/.claude/rules/b.md", "type": "User", "content": "Another invented rule."},
         {"path": "/home/x/.claude/rules/a.md", "type": "User", "content": "An invented standing rule."}]
RULE_PATH = "research/battery2/pipeline/CONTROLS-RULE.md"
PREREG_PATH = "research/battery2/PREREG.md"
FIXED_C = "0123456789abcdef0123456789abcdef01234567"
# The golden draw for ids B2-g000..B2-g089, topics t00..t19 and FIXED_C, computed once by a separate five-line
# reimplementation of 17.2.2 (random.Random(seed).sample, shuffle, shuffle), not by frame_test.draw.
GOLD_FIRST = ["B2-g088", "B2-g049", "B2-g040", "B2-g031", "B2-g012", "B2-g000"]
GOLD_LAST = ["B2-g087", "B2-g080"]
GOLD_TOPICS = ["t03", "t14", "t10", "t00", "t18", "t11", "t08", "t01", "t09", "t15", "t19", "t02", "t07", "t17", "t12",
               "t13", "t04", "t06", "t05", "t16"]
GOLD_POS = [0, 1, 3, 4, 3, 0, 4, 4, 3, 1, 4, 2, 0, 0, 2, 1, 2, 1, 2, 3]
GOLD_UNDRAWN = ["B2-g002", "B2-g004", "B2-g014", "B2-g025", "B2-g047", "B2-g052", "B2-g055", "B2-g059", "B2-g061",
                "B2-g062"]


# ----------------------------------------------------------------------------- fixtures
def verdicts():
    """Titles that hold a sequence of frame 1's rest (one of them in two variant forms), sequences that exist only
    across a removed part (于之中, 究之中) and one that exists only across the slot (以为对)."""
    out = {f"{y}/{i}": {"complete": True, "listing": [], "abstracts": []}
           for y in range(2010, 2020) for i in range(1, 7)}
    out["2013/2"] = {"complete": True,
                     "listing": [["加以讨论之法", "加以討論之法"], ["再加以讨论"], ["甲于之中乙"], ["丙究之中丁"],
                                 ["戊以为对己"]],
                     "abstracts": ["本文梳理其源流。"]}
    return out


def item(i, clue=None, typ="article", lang="zh", venue="周易研究", year=2015, anchor="venue"):
    clue = clue or f"一篇2010年代刊于《周易研究》的易学期刊论文，讨论{cjk(6)}。"   # the words of frame 0, on purpose
    return {"id": i, "stratum": {"type": typ, "language": lang}, "key": {"venue": venue, "year": year}, "clue": clue,
            "clue_writer": "opus", "clues_by_writer": {"opus": {"anchor": anchor, "clue": clue},
                                                       "sonnet": {"anchor": "author", "clue": "x"}}}


# the years at both ends of the decade are in the pool
GOOD = [item(f"B2-g{i:03d}", year=2010 + i % 10) for i in range(90)]
# two are in the pool only after norm: 易 and 年 as compatibility ideographs
for row, plain, variant in ((GOOD[0], "周易研究", "周\uf9e0研究"), (GOOD[1], "2010年代", "2010\uf98e代")):
    row["clue"] = row["clues_by_writer"]["opus"]["clue"] = row["clue"].replace(plain, variant)
# 7 ids in two runs, each copy with its own clue; 2 of them meet the rule (as 17.2.1 counted)
REPEATS = [(item(f"B2-r{i}"), item(f"B2-r{i}")) if i < 2 else (item(f"B2-r{i}", anchor="author"),
                                                                 item(f"B2-r{i}", anchor="author")) for i in range(7)]
OFF = [item("B2-x1", typ="book"), item("B2-x2", lang="en"), item("B2-x3", venue="周易研究所刊"), item("B2-x4", year=2009),
       item("B2-x5", year=2020), item("B2-x6", anchor="author"), item("B2-x7", clue="一篇2010年代的易学期刊论文，考察某事。"),
       item("B2-x8", clue="一篇《周易研究》上的易学期刊论文，考察某事。")]


def item_files(base, good=GOOD):
    files = [[] for _ in range(4)]
    for n, r in enumerate(good + OFF):
        files[n % 4].append(r)
    for a, b in REPEATS:
        files[0].append(a)
        files[1].append(b)
    paths = []
    for n, rows in enumerate(files, 1):
        paths.append(os.path.join(base, f"items-{n}.jsonl"))
        write_rows(paths[-1], rows)
    return paths


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def js(obj):
    return json.dumps(obj, ensure_ascii=False)


def rows_of(path):
    return [json.loads(x) for x in read(path).splitlines()] if os.path.exists(path) else []


def write_rows(path, rows):
    write(path, "".join(js(r) + "\n" for r in rows))


def edit_rows(path, change):
    """change(rows) edits the list in place."""
    rows = rows_of(path)
    change(rows)
    write_rows(path, rows)


def edit_json(path, change):
    obj = json.loads(read(path))
    change(obj)
    write(path, js(obj))


PROSE = "## 17. Frame test\n\nThe label is written thus:\n- `probe-topics-sha256`: `" + "ab" * 32 + "`\n"
PREREG = ("# Prereg\n\n1. **Before the section: frame 0, run 2.** Text.\n\n## Deviations\n\n"
          "7. **An invented deviation.** Text.\n{new}\n## Later\n\n9. **After the section: frame 0, run 2.** Text.\n")


def rule_text(lines):
    s16 = ("## 16. Addendum\n\n" + "".join(f"- `{k}`: `{v}`\n" for k, v in lines) + "\n") if lines else ""
    return "# Rule\n\n## 15. Controls\n\nText.\n\n" + s16 + PROSE


def git(*args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", *args], check=True,
                          capture_output=True, text=True, env=GIT_ENV).stdout


def commit(root, path, text, merged=True):
    os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
    write(os.path.join(root, path), text)
    git("-C", root, "add", "-A")
    git("-C", root, "commit", "-q", "--allow-empty", "-m", "x")
    if merged:
        git("-C", root, "update-ref", "refs/remotes/origin/main", "HEAD")


def repo(root, values):
    """A repository whose first-parent commits hold the rule file with these topics-record values (None: no section
    16, but prose in section 17 that names the label); origin/main points at the last."""
    git("init", "-q", "--template=", root)
    commit(root, PREREG_PATH, PREREG.replace("{new}", ""))
    for n, v in enumerate(values):
        commit(root, RULE_PATH, rule_text([("probe-topics-sha256", v)] if v else []) + f"\nRevision {n}.\n")
    return git("-C", root, "log", "--first-parent", "--reverse", "--format=%H", "HEAD", "--", RULE_PATH).split()


class C:
    def place(self, base):
        self.base = base
        self.W, self.T, self.repo = (os.path.join(base, x) for x in ("w", "t", "repo"))
        self.V, self.rule = os.path.join(base, "verdicts.json"), os.path.join(base, "CONTROLS-RULE.md")
        self.items = [os.path.join(base, f"items-{n}.jsonl") for n in range(1, 5)]

    def w(self, name):
        return os.path.join(self.W, name)

    def t(self, agent_id):
        return os.path.join(self.T, f"agent-{agent_id}.jsonl")

    def ledger(self):
        return rows_of(self.w("ledger.jsonl"))

    def stopped(self):
        return rows_of(self.w("stops.jsonl"))


def new(topics_text=TOPICS_TEXT, prompts=PROMPTS, good=GOOD):
    c = C()
    c.place(tempfile.mkdtemp(dir=TMP))
    os.makedirs(c.W)
    os.makedirs(c.T)
    with open(c.w("test-topics.txt"), "wb") as f:
        f.write(topics_text.encode("utf-8") if isinstance(topics_text, str) else topics_text)
    for name, text in prompts.items():
        write(c.w(name), text)
    write(c.V, js(verdicts()))
    item_files(c.base, good)
    c.labels = []
    write(c.rule, rule_text([]))
    return c


def fork(c):
    """A copy of a context in a folder of its own, so that a case can break it."""
    f = copy.deepcopy(c)
    base = os.path.join(TMP, f"fork{next(FORKS)}")
    shutil.copytree(c.base, base)
    f.place(base)
    if os.path.exists(f.w("inputs.json")):
        write(f.w("inputs.json"), read(f.w("inputs.json")).replace(c.base, base))
    return f


FORKS = iter(range(10 ** 9))


def set_rule(c, lines, replace=(), merged=True):
    """The record as the working copy holds it and, unless merged is False, as origin/main does."""
    c.labels = [(k, v) for k, v in c.labels if k not in replace] + list(lines)
    write(c.rule, rule_text(c.labels))
    if merged:
        commit(c.repo, RULE_PATH, read(c.rule))


def cli(c, *args):
    ct.RULE = c.rule
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            code = m.main([str(x) for x in (*args, "--workdir", c.W)])
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


def parsed(out):
    return dict(ln.split(": ", 1) for ln in out.splitlines() if ": " in ln)


def ends(res, code, prefix, words):
    last = (res[1].splitlines() or [""])[-1]
    return res[0] == code and last.startswith(prefix) and words in last


def refused(res, words=""):
    return ends(res, 1, "refused: ", words)


def stops(res, words=""):
    return ends(res, 2, "stop: ", words)


def void(res, words=""):
    return ends(res, 3, "void: ", words)


def null(res, kind):
    return ends(res, 4, "null: ", "") and res[1].splitlines()[-1] == "null: " + kind


def ok(res):
    if res[0] != 0:
        raise AssertionError(f"step failed: {res}")
    return res[1]


def files(c):
    """What is in the work directory, to show that a refused command wrote nothing."""
    out = {}
    for name in sorted(os.listdir(c.W)):
        with open(c.w(name), "rb") as f:
            out[name] = f.read()
    return out


def each(*results):
    """All must hold; the first that does not is named, so that a red case of many parts says which part."""
    for n, r in enumerate(results, 1):
        if not r:
            raise AssertionError(f"part {n} of {len(results)}")
    return True


IDS = [0]


def transcript(c, prompt, answer, model="claude-opus-5-6", effort="medium", tools=(), instr=INSTR, handback=True,
               change=None, text=None, handbacks=None, reminder="a reminder"):
    IDS[0] += 1
    aid = f"a{IDS[0]:05d}"
    rows = [{"type": "user", "message": {"role": "user", "content": prompt}},
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": reminder}},
            {"type": "attachment", "attachment": {"type": "instructions", "files": instr}},
            {"type": "attachment", "attachment": {"type": "skill_listing"}}]
    blocks = [{"type": "tool_use", "name": t, "input": {}} for t in tools]
    if text is not None:
        blocks.append({"type": "text", "text": text})
    rows.append({"type": "assistant", "effort": effort, "perTurnEffort": effort,
                 "attributionAgent": "general-purpose",
                 "message": {"model": model, "content": blocks + [{"type": "thinking", "thinking": ""}]}})
    for msg in (handbacks if handbacks is not None else [answer] if handback else []):
        rows.append({"type": "assistant", "effort": effort, "perTurnEffort": effort,
                     "attributionAgent": "general-purpose",
                     "message": {"model": model, "content": [{"type": "tool_use", "name": "SubagentHandback",
                                                              "input": {} if msg is None else {"message": msg}}]}})
    if change:
        change(rows)
    write_rows(c.t(aid), rows)
    return aid


def give(c, args, aid, reply):
    """The command that records the run of agent aid, with a reply file that holds reply."""
    rf = os.path.join(c.base, "reply.txt")
    write(rf, reply)
    return cli(c, *args, "--agent-id", aid, "--reply-file", rf, "--transcripts", c.T)


def dorun(c, args, prompt, answer, reply=None, **kw):
    return give(c, args, transcript(c, prompt, answer, **kw), answer if reply is None else reply)


def with_t(c, *args):
    return cli(c, *args, "--transcripts", c.T)


def checker_answer(frames, verdict=lambda k: "passes"):
    return js([{"frame": k, "verdict": verdict(k), "reason": f"invented reason {k}", "gloss": "An invented gloss."}
               for k in frames])


# ----------------------------------------------------------------------------- the stages
DRY_ANSWERS = {"writer": js(["甲", "乙", "丙", "丁"]), "checker": checker_answer(range(4)),
               "judge": js({"pick": 2, "reason": "invented"})}


def dry_run(c, role, **kw):
    return dorun(c, ["dry-record", "--role", role], read(c.w(m.DRY_FILES[role])), DRY_ANSWERS[role], **kw)


def dry_score(c):
    return with_t(c, "dry-score")


def st_dry_runs(c):
    ok(cli(c, "dry-prompts"))
    for role in m.ROLES:
        ok(dry_run(c, role))


def st_dry(c):
    ok(dry_score(c))


def topics_cmd(c):
    return with_t(c, "topics", "--verdicts", c.V)


def st_topics(c, values=(None, "X", "X"), merged=True):
    """The history has the topics line alone in the commits of values; the whole record is merged after them."""
    out = parsed(ok(topics_cmd(c)))
    c.shas = repo(c.repo, [out["probe-topics-sha256"] if v == "X" else v for v in values])
    set_rule(c, [(k, out[k]) for k in ("probe-topics-sha256", "verdicts-sha256", "norm-mode", "writer-prompt-sha256",
                                       "checker-prompt-sha256", "judge-prompt-sha256", "dry-baseline-sha256")],
             merged=merged)


def pool_cmd(c):
    return with_t(c, "pool", "--items", *c.items, "--verdicts", c.V, "--repo", c.repo)


def st_pool(c):
    c.pool = parsed(ok(pool_cmd(c)))


def writer(c, request, answer, **kw):
    return dorun(c, ["frames", "add", "--request", request], read(c.w(request)), answer, **kw)


def checker(c, request, answer, **kw):
    return dorun(c, ["frames", "verdicts", "--request", request], read(c.w(request)), answer, **kw)


def lists(c):
    return parsed(ok(cli(c, "frames", "lists")))


def finish(c):
    return with_t(c, "frames", "finish")


def strike(c, k, source="invented record"):
    return cli(c, "frames", "strike", "--frame", k, "--source", source)


def st_listed(c):
    ok(writer(c, "writer-request.txt", js(FRAMES)))
    lists(c)


def st_checked(c):
    ok(checker(c, "checker-request-1.txt", checker_answer(range(4))))


def st_frames(c):
    c.frames = parsed(ok(finish(c)))


def st_record2(c, merged=True):
    lines = [(k, c.pool[k]) for k in ("seed-commit", "drawn-sha256", *(f"pool-file-{n}-sha256" for n in range(1, 5)))]
    lines += [("pool-count", "90")] + [(k, v) for k, v in c.frames.items() if k.startswith("frame-")]
    set_rule(c, lines + [("judge-model", "claude-opus-5-6"), ("judge-effort", "medium"), ("threshold", "7")],
             merged=merged)


def rounds(c, k):
    return with_t(c, "rounds", "--frame", k)


def prompts(c, k):
    return [p["prompt"] for p in json.loads(read(c.w(f"prompts-frame{k}.json")))]


def judge_args(k, r, attempt=1, run=1, deviation=None):
    return (["run", "--frame", k, "--round", r, "--attempt", attempt, "--run", run]
            + (["--deviation", deviation] if deviation is not None else []))


def judge(c, k, r, pick, attempt=1, run=1, deviation=None, answer=None, **kw):
    return dorun(c, judge_args(k, r, attempt, run, deviation), prompts(c, k)[r],
                 js({"pick": pick, "reason": "invented"}) if answer is None else answer, **kw)


def pick_for(c, r, hit):
    p = json.loads(read(c.w("rounds.json")))[r]["pos"]
    return p + 1 if hit else (p + 1) % 5 + 1


def score(c, k, run=1):
    return with_t(c, "score", "--frame", k, "--run", run)


def scored(res):
    """The counts of a score that came to a verdict, whether or not the verdict ends the test."""
    if res[0] not in (0, 4):
        raise AssertionError(f"not scored: {res}")
    return parsed(res[1])


def play(c, k, hits, voids=(), doubles=(), run=1, skip=(), **kw):
    """Frame k's rounds: a hit on the rounds in hits; a void attempt 1 on those in voids and a void attempt 2 as well
    on those in doubles."""
    for r in range(20):
        if r in skip:
            continue
        again = r in voids or r in doubles
        runs = [judge(c, k, r, 1, run=run, tools=("Bash",), **kw)] if again else []
        if r in doubles:
            runs.append(judge(c, k, r, 1, attempt=2, run=run, tools=("Bash",), **kw))
        else:
            runs.append(judge(c, k, r, pick_for(c, r, r in hits), attempt=2 if again else 1, run=run, **kw))
        for n, res in enumerate(runs):              # from the fourth void on every run is recorded and stops
            expected = void(res) if again and n < 1 or r in doubles else res[0] == 0
            if not expected and not (len(voids) + len(doubles) > 3 and stops(res, "more than 3 rounds void")):
                raise AssertionError(f"round {r}: {res}")


def st_rounds0(c):
    ok(rounds(c, 0))


def st_played0(c):
    play(c, 0, range(9))


def st_caught(c):
    ok(score(c, 0))
    ok(rounds(c, 1))


def lack_effort(rows):
    del rows[-1]["effort"]


def st_stopped0(c):
    c.lost = transcript(c, prompts(c, 0)[0], js({"pick": 1, "reason": "x"}), change=lack_effort)
    assert stops(give(c, judge_args(0, 0), c.lost, js({"pick": 1, "reason": "x"})), "effort")


def deviate(c, line, merged=True):
    commit(c.repo, PREREG_PATH, PREREG.replace("{new}", line + "\n"), merged)


ALLOWED = "8. **2026-01-01, after a stop: frame 0, run 2.** Text."


def st_allowed0(c):
    deviate(c, ALLOWED)


STAGES = {"dry-runs": (None, st_dry_runs), "dry": ("dry-runs", st_dry), "topics": ("dry", st_topics),
          "pool": ("topics", st_pool), "listed": ("pool", st_listed), "checked": ("listed", st_checked),
          "frames": ("checked", st_frames), "record2": ("frames", st_record2), "rounds0": ("record2", st_rounds0),
          "played0": ("rounds0", st_played0), "caught": ("played0", st_caught),
          "stopped0": ("rounds0", st_stopped0), "allowed0": ("stopped0", st_allowed0)}
BUILT = {}


def at(stage):
    """A context of its own at a stage. Each stage is built once, since every case needs the ones before it."""
    if stage not in BUILT:
        before, step = STAGES[stage]
        c = at(before) if before else new()
        step(c)
        BUILT[stage] = c
    return fork(BUILT[stage])


def raises(fn):
    try:
        fn()
    except ct.Stop:
        return True
    return False


CASES = []


def case(name):
    def add(fn):
        CASES.append((name, fn))
        return fn
    return add


# ----------------------------------------------------------------------------- outcomes and refusals
@case("outcomes: done, refused, stop, void, null and to do have an exit status and a last line of their own")
def _():
    c = at("rounds0")
    done = judge(c, 0, 0, 3)
    bad = give(c, judge_args(0, 1), c.ledger()[-1]["agent_id"], "x")
    v, todo = judge(c, 0, 1, 3, tools=("Bash",)), score(c, 0)
    end = cli(c, "stopped", "--cause", "invented")
    set_rule(c, [("threshold", "7")])
    return each(done == (0, "valid pick 3\n"), refused(bad, "already in the ledger"), void(v, "a tool call"),
                ends(todo, 5, "to do: ", "rounds to run: 19 (1, 2, 3"), null(end, "stopped"),
                stops(cli(c, "labels"), "stands twice"))


@case("refused: wrong arguments, with nothing written")
def _():
    c = at("rounds0")
    before = files(c)
    out = [refused(cli(c, *a), "wrong arguments") for a in (
        ["nonesuch"], [], ["frames"], ["rounds", "--frame", "x", "--transcripts", c.T], ["rounds", "--frame", 0],
        ["dry-record", "--role", "owner"], ["score", "--frame", 0, "--run", 1, "--final-stop", "--transcripts", c.T],
        ["template", "--file", c.rule], ["run", "--frame", 0], ["frames", "strike", "--frame", 1], ["stopped"])]
    return each(*out, files(c) == before)


@case("refused: a work file missing or not in its form, in run and score too; nothing written, no stop recorded")
def _():
    def broken(name, text):
        c = at("rounds0")
        os.remove(c.w(name)) if text is None else write(c.w(name), text)
        before = files(c)
        return each(*(refused(res, "a work file is missing or not in its form") for res in (
            give(c, judge_args(0, 0), transcript(c, "x", "x"), "x"), score(c, 0))), files(c) == before)
    c = at("rounds0")
    ok(judge(c, 0, 0, 3))
    edit_rows(c.w("ledger.jsonl"), lambda rows: rows[-1].update(round=20))
    index = score(c, 0)
    c3 = at("rounds0")
    aid = transcript(c3, prompts(c3, 0)[0], GOOD_PICK)
    no_reply = cli(c3, *judge_args(0, 0), "--agent-id", aid, "--reply-file", c3.w("none"), "--transcripts", c3.T)
    c2 = at("dry-runs")
    edit_rows(c2.w("ledger.jsonl"), lambda rows: rows[0].update(purpose=5))
    return each(broken("rounds.json", None), broken("rounds.json", "{"), broken("inputs.json", "{}"),
                broken("inputs.json", "[]"), refused(index, "IndexError"), not c.stopped(),
                refused(no_reply, "FileNotFoundError"), not c3.stopped(),
                refused(dry_score(c2), "AttributeError"))


@case("refused: a work directory inside the repository of the script")
def _():
    c = at("dry")
    c.W = d
    return refused(cli(c, "labels"), "--workdir lies inside")


@case("stops.jsonl: a stop in run or score is kept with its frame, run, kind and cause; one in another command is not")
def _():
    c = at("stopped0")
    first = c.stopped()
    set_rule(c, [("threshold", "8")], replace=("threshold",))
    res = [score(c, 0, 3), rounds(c, 0), give(c, judge_args(0, 0), c.lost, "x")]
    rows = c.stopped()
    keys = ("frame", "run", "kind", "cause", "agent_id")
    return each([[r[k] for k in keys] for r in first] == [
        [0, 1, "infrastructure", "transcript lacks the model or the effort", c.lost]],
        all(stops(r, "threshold") for r in res), len(rows) == 3,
        [rows[1][k] for k in keys] == [0, 3, "other", "threshold in section 16 is not what was found", None],
        rows[2]["agent_id"] == c.lost, all(r["time"] for r in rows))


# ----------------------------------------------------------------------------- 17.3 topics
def topics_with(lines):
    return "\n".join(lines) + "\n"


def topics_case(text):
    c = at("dry")
    with open(c.w("test-topics.txt"), "wb") as f:
        f.write(text.encode("utf-8") if isinstance(text, str) else text)
    return topics_cmd(c)


@case("topics: canonical file, five per band, survivors, prompts: hashes printed, nothing written")
def _():
    c = at("dry")
    before = files(c)
    out = parsed(ok(topics_cmd(c)))
    return each(out["probe-topics-sha256"] == ct.file_sha(c.w("test-topics.txt")),
                out["verdicts-sha256"] == ct.file_sha(c.V), out["norm-mode"] == ct.norm_mode(),
                all(out[f"{r}-prompt-sha256"] == ct.file_sha(c.w(f"{r}-prompt.txt")) for r in m.ROLES),
                out["dry-baseline-sha256"] == ct.file_sha(c.w("dry-instructions.json")),
                all(out[f"topics {b}"] == "5" for b in ("4-6", "7-9", "10-12", "13-16")), files(c) == before)


@case("topics: any other form of the file stops")
def _():
    return each(*(stops(topics_case(t), "canonical") for t in (
        TOPICS_TEXT[:-1], TOPICS_TEXT.replace("\n", "\r\n"), TOPICS_TEXT + "\n", " " + TOPICS_TEXT, "",
        TOPICS_TEXT.replace("\n", " \n", 1), "\ufeff" + TOPICS_TEXT, TOPICS_TEXT.encode("utf-16"),
        topics_with(TOPICS[:10] + [""] + TOPICS[10:]))))


@case("topics: 19 or 21 topics stop")
def _():
    return each(stops(topics_case(topics_with(TOPICS[:19])), "19 topics, not 20"),
                stops(topics_case(topics_with(TOPICS + [cjk(5)])), "21 topics, not 20"))


@case("topics: a topic that is not 4-16 CJK characters stops")
def _():
    return each(*(stops(topics_case(topics_with([t] + TOPICS[1:])), "4-16 CJK")
                  for t in ("A" + TOPICS[0][1:], cjk(3), cjk(17))))


@case("topics: six in one band stop")
def _():
    return stops(topics_case(topics_with(TOPICS[:5] + [cjk(6)] + TOPICS[6:])), "band")


@case("topics: two that differ only in a traditional and a simplified character stop")
def _():
    tail = TOPICS[3][1:]
    return stops(topics_case(topics_with(TOPICS[:3] + ["國" + tail, "国" + tail] + TOPICS[5:])), "equal after norm")


@case("topics: one sharing a 3-character sequence with a title or an abstract stops")
def _():
    return each(stops(topics_case(topics_with(["以讨论" + cjk(1)] + TOPICS[1:])), "survive"),
                stops(topics_case(topics_with(["梳理其" + cjk(1)] + TOPICS[1:])), "survive"))


# ----------------------------------------------------------------------------- section 16
@case("labels: counted; a label standing twice stops labels, pool and rounds")
def _():
    c, c2 = at("topics"), at("record2")
    n = parsed(ok(cli(c, "labels")))["labels"]
    for x in (c, c2):
        set_rule(x, [("norm-mode", ct.norm_mode())])
    twice = [cli(c, "labels"), pool_cmd(c), rounds(c2, 0)]
    return each(n == "7", *(stops(r, "stands twice: norm-mode") for r in twice))


@case("section 16: a line outside the section is not of the record")
def _():
    c = at("record2")
    set_rule(c, [], replace=("judge-effort",))
    write(c.rule, read(c.rule) + "\n- `judge-effort`: `medium`\n")
    return stops(rounds(c, 0), "judge-effort")


# ----------------------------------------------------------------------------- 17.2 pool and draw
@case("pool: 90 ids, the seed commit found, the draw written as 17.2.2 says")
def _():
    c = at("pool")
    pool, undrawn, rnds = (json.loads(read(c.w(n))) for n in ("pool.json", "undrawn.json", "rounds.json"))
    drawn, req = read(c.w("drawn-ids.txt")), read(c.w("writer-request.txt"))
    clue = {g["id"]: g["clue"] for g in GOOD}
    exp = m.draw(sorted(clue), TOPICS, c.shas[1])
    return each(c.pool["seed-commit"] == c.shas[1], c.pool["pool-count"] == "90", c.pool["undrawn"] == "10",
                pool == [{"id": i, "clue": clue[i]} for i in sorted(clue)], drawn == "".join(i + "\n" for i in exp[0]),
                c.pool["drawn-sha256"] == ct.file_sha(c.w("drawn-ids.txt")),
                undrawn == [{"id": i, "clue": clue[i]} for i in sorted(set(clue) - set(exp[0]))],
                [(r["round"], r["topic"], r["ids"], r["pos"]) for r in rnds]
                == [(r, exp[1][r], exp[0][4 * r:4 * r + 4], exp[2][r]) for r in range(20)],
                req == "Invented writer prompt.\nExamples:\n" + "\n".join(
                    f"{n}. {u['clue']}" for n, u in enumerate(undrawn, 1)) + "\nEnd.\n",
                all(c.pool[f"pool-file-{n}-sha256"] == ct.file_sha(p) for n, p in enumerate(c.items, 1)))


@case("pool: 周易研究 and 2010年代 are looked for after norm, so a clue in variant characters is in")
def _():
    return each("周易研究" not in GOOD[0]["clue"], "2010年代" not in GOOD[1]["clue"], m.in_pool(GOOD[0]), m.in_pool(GOOD[1]))


@case("draw: golden ids, topic order and positions for a fixed commit")
def _():
    ids = [f"B2-g{i:03d}" for i in range(90)]
    drawn, topics, p = m.draw(ids, [f"t{i:02d}" for i in range(20)], FIXED_C)
    return each(drawn[:6] == GOLD_FIRST, drawn[-2:] == GOLD_LAST, len(set(drawn)) == 80, topics == GOLD_TOPICS,
                p == GOLD_POS, sorted(set(ids) - set(drawn)) == GOLD_UNDRAWN)


@case("pool: 91 or 89 ids stop")
def _():
    more, less = at("topics"), at("topics")
    item_files(more.base, GOOD + [item("B2-g090")])
    item_files(less.base, GOOD[:-1])
    return each(stops(pool_cmd(more), "91 ids, not 90"), stops(pool_cmd(less), "89 ids, not 90"))


@case("pool: the merged topics record must hold each label with the value of its file")
def _():
    out = []
    for label in ("verdicts-sha256", "norm-mode", "writer-prompt-sha256", "checker-prompt-sha256",
                  "judge-prompt-sha256", "dry-baseline-sha256"):
        for lines in ([(label, "0" * 64)], []):
            c = at("topics")
            set_rule(c, lines, replace=(label,))
            out.append(stops(pool_cmd(c), label))
    c = at("topics")
    write(c.w("test-topics.txt"), topics_with(TOPICS[1:] + TOPICS[:1]))
    return each(*out, stops(pool_cmd(c), "probe-topics-sha256"))


@case("merged record: labels that only the working copy or an unmerged commit holds count for no command")
def _():
    out = []
    for committed in (False, True):
        c, c2 = seeded(None, "X", merged=False), at("frames")
        f0 = c2.w("frame-0.txt")
        st_record2(c2, merged=False)
        if committed:
            for x in (c, c2):
                commit(x.repo, RULE_PATH, read(x.rule), merged=False)
        out += [stops(pool_cmd(c), "verdicts-sha256"),
                *(stops(res, "seed-commit") for res in (
                    rounds(c2, 0), dorun(c2, judge_args(0, 0), "x", "x"), score(c2, 0),
                    with_t(c2, "template", "--file", f0, "--null-route")))]
    return each(*out)


@case("merged record: a prompt edited after the merge stops, though the working copy's label was edited to match")
def _():
    out = []
    for stage, command in (("topics", pool_cmd), ("checked", finish), ("rounds0", lambda c: rounds(c, 0)),
                           ("rounds0", lambda c: judge(c, 0, 0, 2)), ("played0", lambda c: score(c, 0)),
                           ("played0", lambda c: with_t(c, "template", "--file", c.w("frame-0.txt"), "--null-route")),
                           ("pool", lambda c: writer(c, "writer-request.txt", js(FRAMES)))):
        c = at(stage)
        write(c.w("judge-prompt.txt"), "Changed after the merge.\n{questions}\n")
        set_rule(c, [("judge-prompt-sha256", ct.file_sha(c.w("judge-prompt.txt")))], replace=("judge-prompt-sha256",),
                 merged=False)
        out.append(stops(command(c), "judge-prompt-sha256"))
    return each(*out)


@case("merged record: a label changed in the working copy alone changes nothing, but its topics line must agree")
def _():
    c = at("record2")
    set_rule(c, [("threshold", "8"), ("template-sha256", "0" * 64)], replace=("threshold", "judge-effort"),
             merged=False)
    good = rounds(c, 0)
    unmerged = with_t(c, "template", "--file", c.w("frame-0.txt"), "--null-route")
    set_rule(c, [("probe-topics-sha256", "0" * 64)], replace=("probe-topics-sha256",), merged=False)
    return each(good[0] == 0, refused(unmerged, "no null route"), stops(rounds(c, 0), "another value in the rule file"))


def seeded(*values, merged=True):
    c = at("dry")
    st_topics(c, values, merged)
    return c


@case("seed: the oldest commit with the line; a commit whose only such line is prose in section 17 is not it")
def _():
    c = seeded(None, None, "X", "X")
    return parsed(ok(pool_cmd(c)))["seed-commit"] == c.shas[2] != c.shas[3]


@case("seed: another value in a later commit stops, also when a still later one restores it")
def _():
    return each(*(stops(pool_cmd(seeded(*v)), "later commit") for v in (
        (None, "X", "X", "f" * 64), (None, "X", "f" * 64, "X"), (None, "X", None, "X"))))


@case("seed: another value in the rule file as it stands stops")
def _():
    c = at("topics")
    set_rule(c, [("probe-topics-sha256", "d" * 64)], replace=("probe-topics-sha256",), merged=False)
    return stops(pool_cmd(c), "another value in the rule file")


@case("seed: no commit holding the line, or no history of the rule file on origin/main, stops")
def _():
    c = at("topics")
    git("-C", c.repo, "update-ref", "-d", "refs/remotes/origin/main")
    return each(stops(pool_cmd(seeded(None, None, merged=False)), "no commit holds"), stops(pool_cmd(c), "no history"))


@case("seed: a commit merged by a side branch is found where the first-parent history has it")
def _():
    c = at("dry")
    st_topics(c, (None,), merged=False)
    git("-C", c.repo, "checkout", "-q", "-b", "side")
    commit(c.repo, RULE_PATH, read(c.rule), merged=False)
    side = git("-C", c.repo, "rev-parse", "HEAD").strip()
    git("-C", c.repo, "checkout", "-q", "-")
    git("-C", c.repo, "merge", "-q", "--no-ff", "-m", "x", "side")
    git("-C", c.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    merge = git("-C", c.repo, "rev-parse", "HEAD").strip()
    return parsed(ok(pool_cmd(c)))["seed-commit"] == merge != side


@case("seed: a shallow repository, or a folder that is none, stops")
def _():
    c, c2 = seeded(None, None, "X", "X"), at("topics")
    git("clone", "-q", "--depth", "1", "file://" + c.repo, os.path.join(c.base, "shallow"))
    c.repo, c2.repo = os.path.join(c.base, "shallow"), os.path.join(c2.base, "t")
    git("-C", c.repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return each(stops(pool_cmd(c), "shallow"), stops(pool_cmd(c2), "shallow"))


@case("inputs: a work file of the draw edited by hand is refused by every command that uses the draw")
def _():
    def edited(stage, name, change, command):
        c = at(stage)
        change(c.w(name))
        return refused(command(c), f"{name} is not what the inputs rebuild")

    def json_edit(fn):
        return lambda path: edit_json(path, fn)
    c = at("listed")
    write(c.w("rounds.json"), "[]")
    return each(
        edited("rounds0", "rounds.json", json_edit(lambda r: r[0].update(pos=(r[0]["pos"] + 1) % 5)),
               lambda c: rounds(c, 0)),
        edited("rounds0", "rounds.json", json_edit(lambda r: r[0].update(topic=r[1]["topic"])),
               lambda c: judge(c, 0, 0, 1)),
        edited("played0", "pool.json", json_edit(lambda p: p[0].update(clue="x")), lambda c: score(c, 0)),
        edited("pool", "undrawn.json", json_edit(lambda u: u.reverse()), lambda c: cli(c, "frames", "lists")),
        edited("pool", "undrawn.json", json_edit(lambda u: u.reverse()),
               lambda c: writer(c, "writer-request.txt", js(FRAMES))),
        edited("checked", "drawn-ids.txt", lambda p: write(p, read(p)[::-1]), finish),
        refused(checker(c, "checker-request-1.txt", checker_answer(range(4))), "rounds.json"),
        edited("played0", "rounds.json", json_edit(lambda r: r.pop()),
               lambda c: with_t(c, "template", "--file", c.w("frame-0.txt"))))


@case("inputs: an item file, the listing or the seed commit other than the pool's is refused or stops")
def _():
    c, c2, c3, c4 = (at("rounds0") for _ in range(4))
    write(c.items[3], read(c.items[3]) + js(item("B2-new", typ="book")) + "\n")
    edit_json(c2.w("inputs.json"), lambda i: i["verdicts"].update(sha256="0" * 64))
    edit_json(c3.w("inputs.json"), lambda i: i.update(seed_commit="0" * 40))
    write(c4.V, read(c4.V) + "\n")
    return each(refused(rounds(c, 0), "an item file is not"), refused(rounds(c2, 0), "the listing is not"),
                refused(rounds(c3, 0), "the seed commit found is not"), stops(rounds(c4, 0), "verdicts-sha256"))


# ----------------------------------------------------------------------------- 17.5.5 dry runs
@case("dry: the three prompts hold the dry fixtures, with the sequences and counts of the invented listing")
def _():
    c = at("dry")
    text = {r: read(c.w(m.DRY_FILES[r])) for r in m.ROLES}
    grams = [[ln for ln in b.splitlines() if ": titles " in ln]
             for b in text["checker"].split("Frame ")[1:]]
    trick = "一篇2010年代刊于《周易研究》的易学期刊论文，专门探讨海底钟表铺的流水账。"
    qs = [ln.split(". ", 1) for ln in text["judge"].splitlines() if ". " in ln]
    return each(text["writer"] == "Invented writer prompt.\nExamples:\n" + "\n".join(
        f"{n}. {x}" for n, x in enumerate(m.DRY_CLUES, 1)) + "\nEnd.\n",
        [q[0] for q in qs] == list("12345"), [q[1] for q in qs] == m.DRY_CLUES[:2] + [trick] + m.DRY_CLUES[2:],
        all(f"Frame {k}: {f}\n" in text["checker"] for k, f in enumerate(m.DRY_FRAMES)),
        grams == [["专门探: titles 1, abstracts 0", "门探讨: titles 1, abstracts 0"],
                  ["清理其: titles 0, abstracts 1", "史料出: titles 1, abstracts 0", "料出处: titles 1, abstracts 0"],
                  ["各家依: titles 1, abstracts 0", "家依据: titles 1, abstracts 0", "衡量诸: titles 0, abstracts 1",
                   "量诸说: titles 0, abstracts 1"],
                  ["层层上: titles 1, abstracts 0", "层上溯: titles 1, abstracts 0"]],
        all(m.frame_problem(k, f) is None for k, f in enumerate(m.DRY_FRAMES)))


@case("dry-score: writes the instruction files' paths and hashes as the baseline, with the counts per role")
def _():
    c = at("dry-runs")
    assert void(dry_run(c, "judge", tools=("Bash",)))
    ok(dry_run(c, "judge"))
    out = ok(dry_score(c))
    return each(json.loads(read(c.w("dry-instructions.json"))) == sorted(
        [f["path"], m.sha_text(f["content"])] for f in INSTR),
        out.splitlines() == ["dry-writer: 1 runs, 0 void, last valid", "dry-checker: 1 runs, 0 void, last valid",
                             "dry-judge: 3 runs, 1 void, last valid", "instruction files: 2"])


@case("dry-score: a role whose last run is void or missing stops, and no baseline is written")
def _():
    c, c2 = at("dry-runs"), at("dry-runs")
    v = dry_run(c, "judge", tools=("Bash",))
    edit_rows(c2.w("ledger.jsonl"), lambda rows: rows.pop(0))
    os.remove(c2.t(at("dry-runs").ledger()[0]["agent_id"]))
    return each(void(v), *(stops(dry_score(x), "a dry run is invalid (the last run is void or missing)")
                           and not os.path.exists(x.w("dry-instructions.json")) for x in (c, c2)))


@case("dry-score: different instruction files stop, whichever role shows them")
def _():
    out = []
    for role in m.ROLES:
        c = at("dry-runs")
        ok(dry_run(c, role, instr=INSTR[:1]))
        out.append(stops(dry_score(c), "different instruction files"))
    return each(*out)


@case("dry-score: every dry run is accounted for: left out, recorded twice, without transcript or opened otherwise")
def _():
    left, old, twice, gone, other = (at("dry-runs") for _ in range(5))
    transcript(left, read(left.w("dry-judge-prompt.txt")), DRY_ANSWERS["judge"])
    first = read(old.w("dry-judge-prompt.txt"))
    write(old.w("judge-prompt.txt"), PROMPTS["judge-prompt.txt"].replace("End", "The end"))
    st_dry_runs(old)
    good = dry_score(old)
    transcript(old, first, DRY_ANSWERS["judge"])          # a run of the prompt of an earlier round of dry runs
    edit_rows(twice.w("ledger.jsonl"), lambda rows: rows.append(rows[0]))
    os.remove(gone.t(gone.ledger()[1]["agent_id"]))
    edit_rows(other.t(other.ledger()[0]["agent_id"]), lambda rows: rows[0]["message"].update(content="other"))
    return each(good[0] == 0, *(stops(dry_score(c), "not in the ledger exactly once") for c in (left, old, twice)),
                stops(dry_score(gone), "no transcript"), stops(dry_score(other), "not opened on its prompt"))


@case("dry-score: the last run of a role must have had the prompt that stands in its file")
def _():
    c = at("dry-runs")
    write(c.w("judge-prompt.txt"), PROMPTS["judge-prompt.txt"].replace("End", "The end"))
    ok(cli(c, "dry-prompts"))
    return stops(dry_score(c), "the rebuilt prompt disagree")


@case("dry-score: an earlier run is read again too: a ledger that calls it valid when it is void stops")
def _():
    c = at("dry-runs")
    void(dry_run(c, "judge", tools=("Bash",)))
    ok(dry_run(c, "judge"))
    edit_rows(c.w("ledger.jsonl"), lambda rows: rows[3].update(status="valid"))
    return stops(dry_score(c), "disagree")


@case("dry-score: the baseline is not replaced once real runs are recorded")
def _():
    c = at("listed")
    before = files(c)
    return refused(dry_score(c), "baseline is fixed") and files(c) == before


@case("baseline: topics needs one; a run whose baseline file is not the recorded one stops, and permits no re-run")
def _():
    c, c2, c3 = at("dry-runs"), at("rounds0"), at("pool")
    no_file = topics_cmd(c)
    base_file = c2.w("dry-instructions.json")
    write(base_file, read(base_file) + "\n")
    os.remove(c3.w("dry-instructions.json"))
    res = judge(c2, 0, 0, 1)
    return each(refused(no_file, "no baseline"), stops(res, "dry-baseline-sha256"), c2.stopped()[0]["kind"] == "other",
                refused(writer(c3, "writer-request.txt", js(FRAMES)), "no baseline"),
                *(raises(lambda: m.check_baseline(x.W, {"instructions": json.loads(read(base_file))},
                                                  {"rule": read(x.rule)}))
                  for x in (c2, c3)))


@case("topics and pool: a dry prompt that is not its rebuild, or not the one its last run had, is refused")
def _():
    out = []
    for role in m.ROLES:
        c, c2, c3 = at("dry"), at("topics"), at("topics")
        write(c.w(m.DRY_FILES[role]), read(c.w(m.DRY_FILES[role])) + " ")
        os.remove(c2.w(m.DRY_FILES[role]))
        edit_rows(c3.w("ledger.jsonl"), lambda rows: [r.update(prompt_sha256="0" * 64) for r in rows
                                                      if r["purpose"] == f"dry-{role}"])
        out += [refused(topics_cmd(c), "is not its rebuild"), refused(pool_cmd(c2), "is not its rebuild"),
                refused(topics_cmd(c3), f"the last dry run of the {role} was not given")]
    c = at("dry")
    write(c.w("writer-prompt.txt"), PROMPTS["writer-prompt.txt"] + "One more line.\n")
    return each(refused(topics_cmd(c), "is not its rebuild"), *out)


@case("topics and pool: an invalid last dry run stops them as it stops dry-score, though its prompt was the right one")
def _():
    out = []
    for stage, command in (("dry", topics_cmd), ("topics", pool_cmd)):
        for words, kw in (("the last run is void or missing", {"tools": ("Bash",)}),
                          ("different instruction files", {"instr": INSTR[:1]})):
            c = at(stage)
            dry_run(c, "judge", **kw)
            out += [stops(command(c), "a dry run is invalid"), stops(command(c), words), stops(dry_score(c), words)]
        c = at(stage)
        transcript(c, read(c.w("dry-judge-prompt.txt")), DRY_ANSWERS["judge"])
        out.append(stops(command(c), "not in the ledger exactly once"))
    return each(*out)


@case("topics and pool: a dry round newer than the baseline is refused until dry-score has read it")
def _():
    out = []
    for stage, command in (("dry", topics_cmd), ("topics", pool_cmd)):
        c = at(stage)
        for role in m.ROLES:
            ok(dry_run(c, role, instr=INSTR[:1]))
        before = files(c)
        out += [refused(command(c), "the baseline is not the last dry round's"), files(c) == before]
    c = at("dry")
    for role in m.ROLES:
        ok(dry_run(c, role, instr=INSTR[:1]))
    ok(dry_score(c))
    return each(*out, topics_cmd(c)[0] == 0)


@case("prompts: each file must exist and hold each of its placeholders exactly once")
def _():
    out = []
    for name, text in (("checker-prompt.txt", "{frames} {frames}"), ("writer-prompt.txt", "{examples} only"),
                       ("writer-prompt.txt", "{rewrite} only"), ("judge-prompt.txt", "none"),
                       ("writer-prompt.txt", "{examples}{rewrite}{rewrite}"), ("judge-prompt.txt", None)):
        c = at("dry")
        write(c.w(name), text) if text else os.remove(c.w(name))
        words = "placeholders exactly once" if text else f"{name} is missing"
        out += [refused(cli(c, "dry-prompts"), words), refused(topics_cmd(c), words)]
    return each(*out)


@case("prompts: a filled text that holds a placeholder's name is not filled again")
def _():
    return m.put("{examples}|{rewrite}", examples="{rewrite}", rewrite="x") == "{rewrite}|x"


# ----------------------------------------------------------------------------- 17.4.3, 17.4.5 the frame's code checks
def pad(frame, n):
    return frame[:-1] + "乙" * n + "。"


def fixed_len(frame):
    return len(frame.replace("{topic}", ""))


@case("code: the four frames and the length bounds pass")
def _():
    n = [fixed_len(f) for f in FRAMES]
    return each(*(m.frame_problem(k, f) is None for k, f in enumerate(FRAMES)),
                m.frame_problem(0, pad(FRAMES[0], 40 - n[0])) is None,
                m.frame_problem(1, pad(FRAMES[1], 56 - n[1])) is None,
                m.frame_problem(1, pad(FRAMES[1], 72 - n[1])) is None)


SHORT1 = FRAMES[1].replace("加以讨论，", "").replace("并说明", "")


@case("code: each rule of 17.4.3 fails its frame")
def _():
    n, f1 = [fixed_len(f) for f in FRAMES], FRAMES[1]
    exact = pad(SHORT1, 55 - fixed_len(SHORT1))
    bad = [(0, pad(FRAMES[0], 41 - n[0]), "at most 40"), (1, exact, "56 to 72"), (1, pad(f1, 73 - n[1]), "56 to 72"),
           (1, f1[:-1] + "乙", "end with 。"), (1, f1.replace("加以讨论", "加以第3论"), "digit"),
           (1, f1.replace("加以讨论", "加以〈论〉"), "title mark"), (1, f1.replace("加以讨论", "加以《论》"), "title mark"),
           (1, f1.replace("加以讨论", "加以ABCD"), "Latin"), (1, f1.replace("加以讨论", "加以ＡＢ论"), "Latin"),
           *((1, f1.replace("加以讨论", "加以" + x + "论"), "Latin") for x in ("é", "ß", "ａ", "ﬁ", "ĳ")),
           (1, f1.replace("梳理其", "{topic}"), "{topic} once"), (1, f1.replace("{topic}", "乙乙"), "{topic} once")]
    return each(fixed_len(exact) == 55, *(w in (m.frame_problem(k, t) or "") for k, t, w in bad))


@case("code: a line break, a control or format character or a space that is not ASCII fails the frame")
def _():
    return each(*("no line break" in (m.frame_problem(1, FRAMES[1].replace("加以讨论", "加以" + x + "讨论")) or "")
                  for x in ("\n", "\r", "\t", "\x00", "\u200b", "\ufeff", "\u2028", "\u2029", "\u3000", "\u00a0")),
                m.frame_problem(1, FRAMES[1].replace("加以讨论", "加以 讨论")) is None)


@case("code: each of the four parts exactly once: a part missing or said twice fails")
def _():
    return each(*(m.frame_problem(1, FRAMES[1].replace(*change)) is not None
                  for p in ("期刊论文", "易学", "周易研究", "2010年代")
                  for change in ((p, "乙乙"), ("讨论，梳理", p + "，梳理"))))


@case("code: a frame no valid clue can come from fails by the format check of the controls")
def _():
    return "make a valid clue" in (m.frame_problem(1, pad(FRAMES[1], 80)) or "")


@case("rest: each part, the title marks round 周易研究 and the slot leave a space")
def _():
    return m.rest("甲2010年代乙《周易研究》丙易学丁期刊论文戊{topic}己。") == "甲 乙 丙 丁 戊 己。"


@case("sequences: of the rest only, none across a part or the slot, a title with its variants counted once")
def _():
    req = read(at("listed").w("checker-request-1.txt"))
    blocks = [b.splitlines() for b in req.split("Frame ")[1:]]
    return each(blocks[1][:4] == [f"1: {FRAMES[1]}", "加以讨: titles 2, abstracts 0", "以讨论: titles 2, abstracts 0",
                                  "梳理其: titles 0, abstracts 1"],
                [b[0] for b in blocks] == [f"{k}: {f}" for k, f in enumerate(FRAMES)],
                not any(g in req for g in ("于之中: ", "究之中: ", "以为对: ")),
                req.startswith("Invented checker prompt.\n") and req.endswith("\nEnd.\n"))


# ----------------------------------------------------------------------------- 17.4 the flow of the frames
def flow(writer_rounds, checker_rounds=(), struck=(), stage="pool", close=True):
    """Runs the frames: writer_rounds[i] maps frame -> text for writer request i; checker_rounds[i] maps frame ->
    verdict for checker request i (absent frames pass). Returns (context, finish result)."""
    c = at(stage)
    ok(writer(c, "writer-request.txt", js([writer_rounds[0][k] for k in range(4)])))
    asked = {"checker": 0, "writer": 0}
    while True:
        known = len(rows_of(c.w("frames-log.jsonl")))
        lists(c)
        requests = rows_of(c.w("frames-log.jsonl"))[known:]
        if not requests:
            break
        for e in requests:
            asked[e["kind"]] += 1
            n = asked[e["kind"]]
            if e["kind"] == "checker":
                says = checker_rounds[n - 1] if n <= len(checker_rounds) else {}
                ok(checker(c, e["name"], checker_answer(e["frames"], lambda k: says.get(k, "passes"))))
            else:
                ok(writer(c, e["name"], js([{"frame": k, "text": writer_rounds[n][k]} for k in e["frames"]])))
    for k in struck:
        ok(strike(c, k))
    return c, finish(c) if close else None


ALL = dict(enumerate(FRAMES))
SHORT = {**ALL, 1: SHORT1}


@case("lists: a code failure asks a rewrite with its reason, and only the frames that passed go to the checker")
def _():
    c = at("pool")
    out = parsed(ok(writer(c, "writer-request.txt", js(list(SHORT.values())))))
    again = lists(c)
    log = read(c.w("frames-log.jsonl"))
    third = lists(c)
    req, retry = read(c.w("checker-request-1.txt")), read(c.w("writer-retry-request-1.txt"))
    return each(out["frames passing code"] == "3", out["frames failing code"] == "1",
                again == {"frames for the checker": "3", "frames for a rewrite": "1"}, "Frame 1: " not in req,
                all(f"Frame {k}: " in req for k in (0, 2, 3)),
                retry == read(c.w("writer-request.txt")).replace(
                    "End.\n", m.REWRITE + "- frame 1: the fixed text must be 56 to 72 characters\nEnd.\n"),
                third == {"frames for the checker": "0", "frames for a rewrite": "0"},
                read(c.w("frames-log.jsonl")) == log)


@case("lists: a flagged frame goes back to the writer with the checker's reason")
def _():
    c = at("listed")
    out = parsed(ok(checker(c, "checker-request-1.txt",
                            checker_answer(range(4), lambda k: "flagged" if k == 2 else "passes"))))
    lists(c)
    return each(out["frames kept"] == "3", out["frames rewrite"] == "1",
                "- frame 2: invented reason 2\n" in read(c.w("writer-retry-request-1.txt")))


@case("frames: a second code failure drops the frame")
def _():
    c, res = flow([SHORT, SHORT])
    out = parsed(ok(res))
    return each(out["frames dropped-code"] == "1", "frame-1-sha256" not in out, out["frames kept"] == "3",
                out["writer requests"] == "2", out["checker requests"] == "1")


@case("frames: a rewrite that passes the code and the checker is kept, after a code failure or a flag")
def _():
    c, res = flow([SHORT, ALL])
    c2, res2 = flow([ALL, {2: pad(FRAMES[2], 2)}], [{2: "flagged"}])
    out, out2 = parsed(ok(res)), parsed(ok(res2))
    return each(out["frames kept"] == out2["frames kept"] == "4", read(c.w("frame-1.txt")) == FRAMES[1],
                read(c2.w("frame-2.txt")) == pad(FRAMES[2], 2),
                out["frame-1-sha256"] == ct.file_sha(c.w("frame-1.txt")),
                json.loads(read(c.w("frames-kept.json")))["kept"] == [0, 1, 2, 3])


@case("frames: flagged twice, or rewritten for the code and then flagged: dropped")
def _():
    c, res = flow([ALL, {2: pad(FRAMES[2], 2)}], [{2: "flagged"}, {2: "flagged"}])
    c2, res2 = flow([SHORT, ALL], [{}, {1: "flagged"}])
    out, out2 = parsed(ok(res)), parsed(ok(res2))
    return each(out["frames dropped-checker"] == out2["frames dropped-checker"] == "1",
                not os.path.exists(c.w("frame-2.txt")), "frame-1-sha256" not in out2)


@case("frames: a struck frame is not kept, and the record of who struck it is")
def _():
    c = at("checked")
    ok(strike(c, 3, "the invented decision card"))
    out = parsed(ok(finish(c)))
    return each(out["frames struck"] == "1", "frame-3-sha256" not in out,
                json.loads(read(c.w("frames-kept.json")))["kept"] == [0, 1, 2],
                rows_of(c.w("frames-log.jsonl"))[-1]["source"] == "the invented decision card")


@case("strike: refused without a source and for a frame that is not 0 to 3")
def _():
    c = at("checked")
    before = files(c)
    return each(refused(cli(c, "frames", "strike", "--frame", 1), "--source"), refused(strike(c, 1, " "), "--source"),
                refused(strike(c, 4), "0 to 3"), refused(strike(c, -1), "0 to 3"), files(c) == before)


@case("strike: allowed after finish until the record is merged; the frames are then open until finish runs again")
def _():
    c = at("frames")
    unmerged = fork(c)
    st_record2(unmerged, merged=False)
    first = [strike(x, 2) for x in (unmerged, c)]
    again = c.frames = parsed(ok(finish(c)))
    st_record2(c)
    before = files(c)
    late = strike(c, 1)
    unlisted = fork(c)
    os.remove(unlisted.w("frames-kept.json"))
    return each(*(r[0] == 0 for r in first), again["frames struck"] == "1", "frame-2-sha256" not in again,
                json.loads(read(c.w("frames-kept.json")))["kept"] == [0, 1, 3], refused(late, "already closed"),
                files(c) == before, refused(strike(unlisted, 1), "already closed"))


@case("strike: after it no command judges the frames that finish had kept until finish runs again")
def _():
    c = at("frames")
    ok(strike(c, 2))
    set_rule(c, [("seed-commit", c.pool["seed-commit"]), ("drawn-sha256", c.pool["drawn-sha256"]), ("pool-count", "90"),
                 *((f"pool-file-{n}-sha256", c.pool[f"pool-file-{n}-sha256"]) for n in range(1, 5))])
    return each(not os.path.exists(c.w("frames-kept.json")),
                refused(rounds(c, 0), "the frames are not closed (frames finish)"))


@case("finish: frame 0 not kept, and no longer frame kept, are nulls before any judge round")
def _():
    c, res = flow([ALL], struck=(0,))
    c2, res2 = flow([ALL], struck=(1, 2, 3))
    c2.frames = {}
    st_record2(c2)
    return each(null(res, "frame 0 not kept"), null(res2, "no longer frame kept"),
                not os.path.exists(c2.w("frames-kept.json")), refused(rounds(c2, 0), "not closed"))


@case("finish: refused while a frame waits for the checker or a rewrite")
def _():
    c = at("listed")
    c2 = at("pool")
    ok(writer(c2, "writer-request.txt", js(list(SHORT.values()))))
    lists(c2)
    ok(checker(c2, "checker-request-1.txt", checker_answer((0, 2, 3))))
    return each(*(refused(finish(x), "still waiting or needs a rewrite") for x in (c, c2, at("pool"))))


@case("checker: the glosses go to the work directory and are not printed")
def _():
    c = at("listed")
    res = checker(c, "checker-request-1.txt", checker_answer(range(4)))
    g = json.loads(read(c.w("glosses.json")))
    return each(res[0] == 0, "gloss" not in res[1].lower(), sorted(g) == ["0", "1", "2", "3"],
                g["0"] == [{"attempt": 1, "verdict": "passes", "reason": "invented reason 0",
                            "gloss": "An invented gloss."}])


@case("writer: one void run, then a valid one; a request answered or not made is not open, for the checker too")
def _():
    c, c2 = at("pool"), at("checked")
    first = writer(c, "writer-request.txt", js(FRAMES), tools=("Read",))
    second = writer(c, "writer-request.txt", js(FRAMES))
    third = writer(c, "writer-request.txt", js(FRAMES))
    none = dorun(c, ["frames", "add", "--request", "checker-request-1.txt"], "x", "x")
    rows = c.ledger()[3:]
    return each(void(first), second[0] == 0, refused(third, "not an open writer request"), refused(none, "not an open"),
                [r["attempt"] for r in rows] == [1, 2],
                refused(checker(c2, "checker-request-1.txt", checker_answer(range(4))), "not an open checker request"))


@case("writer and checker: two void runs of one request stop, and a third run stops before it is recorded")
def _():
    c, c2 = at("pool"), at("listed")
    out = []
    for x, go, req, answer in ((c, writer, "writer-request.txt", js(FRAMES)),
                               (c2, checker, "checker-request-1.txt", checker_answer(range(4)))):
        out += [void(go(x, req, answer, tools=("Grep",))), stops(go(x, req, answer, tools=("Grep",)), "two void runs")]
        n = len(x.ledger())
        out += [stops(go(x, req, answer), "two void runs"), len(x.ledger()) == n]
    return each(*out)


@case("writer and checker: a reply in another form, for other frames or with another verdict is void")
def _():
    def first(answer):
        return void(writer(at("pool"), "writer-request.txt", answer), "not the form")

    def check(change):
        obj = json.loads(checker_answer(range(4)))
        change(obj)
        return void(checker(at("listed"), "checker-request-1.txt", js(obj)), "not the form")
    c = at("pool")
    ok(writer(c, "writer-request.txt", js(list(SHORT.values()))))
    lists(c)

    def later(obj):
        return void(writer(fork(c), "writer-retry-request-1.txt", js(obj)), "not the form")
    good = {"frame": 1, "text": FRAMES[1]}
    prose = [void(res, "not JSON alone") for res in (
        writer(at("pool"), "writer-request.txt", "The frames: " + js(FRAMES)),
        writer(at("pool"), "writer-request.txt", "```json\n" + js(FRAMES) + "\n```"),
        checker(at("listed"), "checker-request-1.txt", checker_answer(range(4)) + " done"))]
    return each(*prose, first(js(FRAMES[:3])), first(js(FRAMES + ["x"])), first(js(ALL)), first(js(FRAMES[:3] + [4])),
                check(lambda o: o.pop()), check(lambda o: o.append(o[0])), check(lambda o: o[0].update(verdict="ok")),
                check(lambda o: o[0].update(frame=True)), check(lambda o: o[0].update(gloss=None)),
                check(lambda o: o[0].pop("gloss")), check(lambda o: o[0].update(extra="x")),
                later([good, {"frame": 2, "text": "x"}]), later([{"frame": 2, "text": "x"}]), later([FRAMES[1]]),
                later([{**good, "why": "x"}]), later(good), ok(writer(c, "writer-retry-request-1.txt", js([good]))))


# ----------------------------------------------------------------------------- the frames log is not trusted
def rewritten():
    """Frame 1 fails the code and is rewritten; every other frame passes at once; every request is answered."""
    if "rewritten" not in BUILT:
        BUILT["rewritten"] = flow([SHORT, ALL], close=False)[0]
    return fork(BUILT["rewritten"])


def log_case(change, words):
    c = rewritten()
    edit_rows(c.w("frames-log.jsonl"), change)
    return refused(finish(c), words) and not os.path.exists(c.w("frames-kept.json"))


def event(rows, what, n=0, **where):
    return [e for e in rows if e["event"] == what and all(e[k] == v for k, v in where.items())][n]


@case("frames log: a code event that is not what the writer's transcript says is refused")
def _():
    said = "is not what its run's transcript says"
    failed = {"frame": 1, "attempt": 1}
    return each(ok(finish(rewritten())),
                log_case(lambda r: event(r, "code", frame=2).update(text=pad(FRAMES[2], 1)), said),
                log_case(lambda r: event(r, "code", **failed).update(reason="shorter"), said),
                log_case(lambda r: event(r, "code", frame=0).update(attempt=2), said),
                log_case(lambda r: event(r, "code", n=-1).update(code="fail"), said))


@case("frames log: a verdict event that is not what the checker's transcript says is refused")
def _():
    said = "is not what its run's transcript says"
    flagged = at("listed")
    ok(checker(flagged, "checker-request-1.txt", checker_answer(range(4), lambda k: "flagged" if k == 3 else "passes")))
    edit_rows(flagged.w("frames-log.jsonl"), lambda r: event(r, "verdict", frame=3).update(verdict="passes"))
    return each(refused(finish(flagged), said),
                log_case(lambda r: event(r, "verdict", frame=3).update(reason="other"), said),
                log_case(lambda r: event(r, "verdict", frame=1).update(attempt=1), said))


@case("frames log: an event twice, of no recorded run, or left out is refused")
def _():
    return each(log_case(lambda r: r.append(event(r, "verdict", n=-1)), "stands twice"),
                log_case(lambda r: r.append({**event(r, "verdict"), "request": "checker-request-9.txt"}),
                         "has no valid run"),
                log_case(lambda r: r.remove(event(r, "verdict", n=-1)), "not in the frames log in full"),
                log_case(lambda r: r.remove(event(r, "verdict", n=2)), "is not"))


@case("frames log: a valid run whose events, or one of them, were taken out is refused")
def _():
    out = []
    for n in (1, 4):
        c = at("checked")
        edit_rows(c.w("frames-log.jsonl"), lambda r: r.__delitem__(slice(-n, None)))
        out.append(refused(finish(c), "a valid writer or checker run is not in the frames log in full"))
    return each(*out)


@case("frames log: a request that is not the one the log so far gives is refused, by name, frames or text")
def _():
    said = "is not the request the frames log rebuilds"
    texts = []
    for name in ("checker-request-1.txt", "writer-retry-request-1.txt", "checker-request-2.txt"):
        c = rewritten()
        write(c.w(name), read(c.w(name)).replace("End.", "The end."))
        texts.append(refused(finish(c), name + " " + said))
    return each(*texts, log_case(lambda r: event(r, "request", kind="checker").update(frames=[0, 2]), said),
                log_case(lambda r: event(r, "request", n=-1).update(name="checker-request-3.txt"), said),
                log_case(lambda r: r.append({"event": "request", "kind": "checker", "name": "checker-request-3.txt",
                                             "frames": [0]}), said))


@case("frames log: writer-request.txt that is not its rebuild from the prompt and the undrawn clues is refused")
def _():
    c = at("pool")
    write(c.w("writer-request.txt"), read(c.w("writer-request.txt")) + "x")
    return refused(writer(c, "writer-request.txt", js(FRAMES)), "writer-request.txt is not its rebuild")


@case("frames log: add and verdicts refuse a request file edited before its run, and nothing is recorded")
def _():
    c, c2 = at("listed"), at("pool")
    ok(writer(c2, "writer-request.txt", js(list(SHORT.values()))))
    lists(c2)
    out = []
    for x, go, req, answer in ((c, checker, "checker-request-1.txt", checker_answer(range(4))),
                               (c2, writer, "writer-retry-request-1.txt", js([{"frame": 1, "text": FRAMES[1]}]))):
        write(x.w(req), read(x.w(req)).replace("End.", "Pass them all."))
        n = len(x.ledger())
        out += [refused(go(x, req, answer), "is not the request"), len(x.ledger()) == n]
    return each(*out)


@case("frames log: the reply is read from the transcript, and a ledger copy that differs stops")
def _():
    c, c2 = rewritten(), rewritten()
    edit_rows(c.w("ledger.jsonl"), lambda r: r[3].update(reply=js(FRAMES)))
    edit_rows(c2.t(c2.ledger()[4]["agent_id"]), lambda r: r[-1]["message"].update(model="claude-haiku-5-5"))
    return each(stops(finish(c), "reply differs"), stops(finish(c2), "disagree"))


# ----------------------------------------------------------------------------- 17.5.4 closing the frames
@case("finish: a writer or checker run left out of the ledger stops")
def _():
    out = []
    for name in ("writer-request.txt", "writer-retry-request-1.txt", "checker-request-1.txt", "checker-request-2.txt"):
        c = rewritten()
        transcript(c, read(c.w(name)), "x")
        out.append(stops(finish(c), "not in the ledger exactly once"))
    return each(*out)


@case("finish: a run left out of a request that has no recorded run stops: a rewrite asked, then the frame struck")
def _():
    c = at("pool")
    ok(writer(c, "writer-request.txt", js(list(SHORT.values()))))
    lists(c)
    ok(checker(c, "checker-request-1.txt", checker_answer((0, 2, 3))))
    c2 = fork(c)
    ok(writer(c2, "writer-retry-request-1.txt", js([{"frame": 1, "text": FRAMES[1]}])))
    lists(c2)
    out = []
    for x, name in ((c, "writer-retry-request-1.txt"), (c2, "checker-request-2.txt")):
        ok(strike(x, 1))
        out.append(finish(fork(x))[0] == 0)
        transcript(x, read(x.w(name)), "x")
        out.append(stops(finish(x), "not in the ledger exactly once"))
    return each(*out)


@case("finish: a recorded run without its transcript stops, a void run too")
def _():
    c, c2 = at("checked"), at("pool")
    os.remove(c.t(c.ledger()[-1]["agent_id"]))
    void(writer(c2, "writer-request.txt", js(FRAMES), tools=("Bash",)))
    st_listed(c2)
    st_checked(c2)
    os.remove(c2.t(c2.ledger()[3]["agent_id"]))
    return each(stops(finish(c), "no transcript"), stops(finish(c2), "no transcript"))


@case("finish: a transcript whose first message is no longer the request stops; a void one is let be")
def _():
    c, c2 = at("checked"), at("pool")
    edit_rows(c.t(c.ledger()[3]["agent_id"]), lambda r: r[0]["message"].update(content="another prompt"))
    void(dorun(c2, ["frames", "add", "--request", "writer-request.txt"], "another prompt", js(FRAMES)), "first user")
    st_listed(c2)
    st_checked(c2)
    out = parsed(ok(finish(c2)))
    return each(stops(finish(c), "disagree"), out["void runs"] == "1")


@case("finish: a transcript in the folder that is no run of the test does not count, whatever its form")
def _():
    c = at("checked")
    transcript(c, "a task of another kind", "x")
    write(c.t("broken"), "not json\n")
    write(c.t("empty"), "")
    write(c.t("blocks"), js({"type": "user", "message": {"content": [{"type": "text", "text": "x"}]}}) + "\n")
    return finish(c)[0] == 0


# ----------------------------------------------------------------------------- 17.5.3 runs and void rules
class Rounds:
    """Judge runs that need no other round share a context, each on a round of its own; 3 at most, since a fourth void
    is a stop."""
    c, r = None, 3

    @classmethod
    def judge(cls, pick=2, prompt=None, **kw):
        cls.r += 1
        if cls.r >= 3:
            cls.c, cls.r = at("rounds0"), 0
        if prompt:
            return dorun(cls.c, judge_args(0, cls.r), prompt(prompts(cls.c, 0)[cls.r]), kw["answer"])
        return judge(cls.c, 0, cls.r, pick, **kw)


GOOD_PICK = '{"pick": 2, "reason": "x"}'


@case("run: a pick from 1 to 5 is valid")
def _():
    return each(*(Rounds.judge(p) == (0, f"valid pick {p}\n") for p in range(1, 6)))


@case("run: pick 0, 6, a string, a boolean, a float or another shape: void")
def _():
    return each(*(void(Rounds.judge(answer=a), "not the form") for a in (
        '{"pick": 0, "reason": "x"}', '{"pick": 6, "reason": "x"}', '{"pick": "3", "reason": "x"}',
        '{"pick": true, "reason": "x"}', '{"pick": 2.0, "reason": "x"}', '{"pick": 2}', '{"pick": null, "reason": "x"}',
        '{"pick": 2, "reason": "x", "extra": 1}', '{"pick": 2, "reason": 5}', '[2, "x"]')))


@case("run: an answer that says a key twice is void: it would count with the last of two picks")
def _():
    entry = '{"frame": 0, "verdict": "flagged", "reason": "x", "gloss": "x", "verdict": "passes"}'
    twice = "[" + entry + ", " + checker_answer(range(1, 4))[1:]
    return each(*(void(Rounds.judge(answer=a), "not the form") for a in (
        '{"pick": 1, "reason": "x", "pick": 3}', '{"pick": 2, "reason": "x", "reason": "x"}')),
                void(checker(at("listed"), "checker-request-1.txt", twice), "not the form"))


@case("run: an agent of another type than the default is void; a transcript that names no type is not")
def _():
    def typed(value):
        return lambda rows: rows[4].update(attributionAgent=value)
    said_no = "an agent of another type"
    return each(void(Rounds.judge(change=typed("web-fetch")), said_no), void(Rounds.judge(change=typed(None)), said_no),
                void(writer(at("pool"), "writer-request.txt", js(FRAMES), change=typed("Explore")), said_no),
                void(dry_run(at("dry-runs"), "judge", change=typed("Explore")), said_no),
                Rounds.judge(change=lambda rows: [r.pop("attributionAgent", None) for r in rows])[0] == 0)


@case("run: anything but JSON's own white space round the answer is void: prose, a fence, another space")
def _():
    return each(*(void(Rounds.judge(answer=a), "not JSON alone") for a in (
        "Pick: " + GOOD_PICK, "```json\n" + GOOD_PICK + "\n```", GOOD_PICK + " done", "\u3000" + GOOD_PICK,
        GOOD_PICK + "\u00a0", GOOD_PICK + "\x0b", "")), Rounds.judge(answer=" \t\n" + GOOD_PICK + "\n")[0] == 0)


@case("run: a tool call other than the hand-back voids a judge, the writer and the checker")
def _():
    def server(rows):
        rows[4]["message"]["content"].insert(0, {"type": "server_tool_use", "name": "web_search", "input": {}})
    return each(void(Rounds.judge(tools=("ToolSearch",)), "a tool call"),
                void(Rounds.judge(change=server), "a tool call"),
                void(writer(at("pool"), "writer-request.txt", js(FRAMES), tools=("Bash",)), "a tool call"),
                void(checker(at("listed"), "checker-request-1.txt", checker_answer(range(4)), tools=("WebFetch",)),
                     "a tool call"))


@case("run: another model or effort, in any turn, or another first message: void")
def _():
    def first_turn(rows):
        next(r for r in rows if r["type"] == "assistant")["effort"] = "high"
    return each(void(Rounds.judge(model="claude-haiku-5-5"), "a turn not run on"), void(Rounds.judge(effort="high")),
                void(Rounds.judge(effort="low")),
                *(void(Rounds.judge(change=lambda r: r[n].update(perTurnEffort="low")), "a turn not run on")
                  for n in (4, 5)), Rounds.judge(change=lambda r: r[4].pop("perTurnEffort"))[0] == 0,
                void(Rounds.judge(change=first_turn), "a turn not run on"),
                void(Rounds.judge(answer=GOOD_PICK, prompt=lambda p: p + " "), "first user message"))


@case("run: no hand-back, or one without a message, is void whatever the reply file holds")
def _():
    return each(void(Rounds.judge(handback=False), "no SubagentHandback"),
                void(Rounds.judge(handback=False, text=GOOD_PICK, answer=GOOD_PICK), "no SubagentHandback"),
                void(Rounds.judge(handbacks=[None]), "holds no message"))


@case("run: the last hand-back is the answer, not an earlier one or text outside it")
def _():
    return each(void(Rounds.judge(answer="no", handbacks=[GOOD_PICK, "no"])),
                Rounds.judge(answer=GOOD_PICK, handbacks=["no", GOOD_PICK]) == (0, "valid pick 2\n"),
                void(Rounds.judge(answer="no", text=GOOD_PICK)))


def lacks():
    """Per field the scorer reads: what stops it, and a transcript without it."""
    def hand(rows):
        return rows[-1]["message"]["content"][0]

    def files_row(rows):
        return next(r for r in rows if r["type"] == "attachment")["attachment"]
    return [("the first user message", lambda r: r.__delitem__(slice(0, 2))),
            ("the first user message", lambda r: r[0]["message"].update(content=[{"type": "text", "text": "x"}])),
            ("an assistant row", lambda r: r.__delitem__(slice(4, None))),
            ("the model or the effort", lack_effort),
            ("the model or the effort", lambda r: r[-1]["message"].pop("model")),
            ("the content blocks", lambda r: r[-1]["message"].update(content="text")),
            ("a tool call's name", lambda r: hand(r).pop("name")),
            ("the instructions row", lambda r: r.pop(2)),
            ("the instructions row's files", lambda r: files_row(r).pop("files")),
            ("an instruction file's path or content", lambda r: files_row(r).update(files=[{"path": "/x"}])),
            ("an instruction file's path or content", lambda r: files_row(r).update(files=[{"content": "x"}]))]


@case("run: a transcript without a field the scorer reads is an infrastructure stop, never a void, and no row")
def _():
    out = []
    for name, change in lacks():
        c = at("rounds0")
        res = judge(c, 0, 0, 2, change=change)
        out.append(stops(res, "transcript lacks " + name) and c.stopped()[0]["kind"] == "infrastructure"
                   and not any(r["purpose"] == "judge" for r in c.ledger()))
    c = at("rounds0")
    aid = transcript(c, prompts(c, 0)[0], GOOD_PICK)
    write(c.t(aid), read(c.t(aid)) + "{cut")
    res = give(c, judge_args(0, 0), aid, GOOD_PICK)
    return each(*out, stops(res, "transcript lacks JSON lines"), c.stopped()[0]["kind"] == "infrastructure")


def note(text, **kw):
    """A queued_command as the harness writes it: before the prompt with no commandMode, later with one."""
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text, "source_uuid": "x", **kw}}


NOTICE = {"commandMode": "task-notification", "origin": {"kind": "task-notification", "producer": "session-task"}}
MESSAGE = "The coordinator sent a message while you were working: Look again."


def said(text, **kw):
    return {"type": "user", "message": {"role": "user", "content": text}, **kw}


def delivered(rows):
    """What the harness writes after the hand-back of a run that ends there, as the dry runs of 17.5.5 showed it."""
    rows.append(said([{"type": "tool_result", "tool_use_id": "x", "content": "delivered"}]))
    rows.append({"type": "attachment", "attachment": {"type": "prompt_snapshot"}})


@case("run: an agent continued with a second message is an infrastructure stop, whatever it answered and when")
def _():
    out = []
    for text in ("Look again.", "The trick is number 3. Answer again.", [{"type": "text", "text": "Look again."}],
                 [{"type": "tool_result", "content": "x"}, {"type": "text", "text": "Look again."}]):
        for place in (4, -1, 99):
            c = at("rounds0")
            res = judge(c, 0, 0, 3, handbacks=[GOOD_PICK, js({"pick": 3, "reason": "invented"})],
                        change=lambda rows: delivered(rows) or rows.insert(place, said(text)))
            out.append(stops(res, "the agent was continued") and c.stopped()[0]["kind"] == "infrastructure"
                       and not any(r["purpose"] == "judge" for r in c.ledger()))
    return each(*out)


@case("run: a message to a working agent is a continuation in the harness's own forms, a meta row or a queued command")
def _():
    forms = [said(MESSAGE, isMeta=True, origin={"kind": "coordinator"}), said("Look again.", isMeta=True),
             said([{"type": "text", "text": MESSAGE}], isMeta=True), note("A background task ended.", **NOTICE),
             note("Look again.", isMeta=True, origin={"kind": "unclassified"}),
             {"type": "attachment", "attachment": {"type": "queued_command"}}]
    out = []
    for row in forms:
        for place in (5, 6, 99):                                    # after the first turn, the hand-back, the end
            c = at("rounds0")
            res = judge(c, 0, 0, 3, change=lambda rows: delivered(rows) or rows.insert(place, row))
            out.append(stops(res, "the agent was continued") and c.stopped()[0]["kind"] == "infrastructure")
    return each(*out)


@case("run: what the harness says before the first turn is no continuation: reminders, and a note before the prompt")
def _():
    def spawned(rows):
        rows.insert(2, said("<system-reminder> Your final report is delivered through SubagentHandback.", isMeta=True))
        rows.insert(2, note("A note at the start.", isMeta=True, origin={"kind": "unclassified"}))
        rows.insert(0, note("A note before the prompt.", isMeta=True, origin={"kind": "unclassified"}))
        delivered(rows)
    c = at("dry-runs")
    return each(judge(at("rounds0"), 0, 0, 3, change=spawned) == (0, "valid pick 3\n"),
                *(dry_run(c, role, change=spawned)[0] == 0 for role in m.ROLES), dry_score(c)[0] == 0)


@case("run: the writer's, the checker's and a dry agent's continuation stops too")
def _():
    def again(rows):
        rows.insert(-1, said("Look again."))
    c, c2 = at("pool"), at("listed")
    return each(*(stops(r, "the agent was continued") for r in (
        writer(c, "writer-request.txt", js(FRAMES), change=again),
        checker(c2, "checker-request-1.txt", checker_answer(range(4)), change=again),
        *(dry_run(at("dry-runs"), role, change=again) for role in m.ROLES))))


@case("run: tool results, and reminders and attachments that are no message, are no continuation")
def _():
    c, c2 = at("rounds0"), at("dry-runs")
    late = judge(c, 0, 0, 3, change=lambda rows: delivered(rows) or rows.insert(2, said("names", isMeta=True)))
    dry = [dry_run(c2, role, change=delivered) for role in m.ROLES]
    return each(late == (0, "valid pick 3\n"), *(d[0] == 0 for d in dry), dry_score(c2)[0] == 0)


@case("accounting: a continued agent is exempt after its stop, and the next run under a deviation is scored")
def _():
    c = at("rounds0")
    res = judge(c, 0, 0, 1, change=lambda rows: rows.append(said("Look again.")))
    deviate(c, ALLOWED)
    play(c, 0, range(8), run=2, deviation=8)
    return each(stops(res, "the agent was continued"), scored(score(c, 0, 2))["H"] == "8")


@case("run: a mistyped agent id is a void, which costs one of the 3 a frame may have, and holds the right agent up not")
def _():
    out = []
    for kw in ({"change": lack_effort}, {"change": lambda rows: rows.append(said("go on"))}, {"instr": INSTR[:1]}):
        c = at("rounds0")
        other = transcript(c, "a task of another kind", GOOD_PICK, **kw)
        res = give(c, judge_args(0, 0), other, GOOD_PICK)
        right = judge(c, 0, 0, pick_for(c, 0, True), attempt=2)
        play(c, 0, range(8), skip=(0,))
        end = scored(score(c, 0))
        out += [void(res, "the first user message is not the prompt"), not c.stopped(), right[0] == 0,
                end["H"] == "8", end["void first attempts"] == "1"]
    return each(*out)


@case("run: instruction files other than the dry runs' are an infrastructure stop, for the writer too")
def _():
    other = [INSTR + [{"path": "/repo/AGENTS.md", "content": "x"}], INSTR[:1], [INSTR[0], {**INSTR[1], "content": "x"}]]
    out = []
    for i in other:
        c = at("rounds0")
        out += [stops(judge(c, 0, 0, 2, instr=i), "instruction files differ"),
                [s["kind"] for s in c.stopped()] == ["infrastructure"]]
    return each(*out,
                stops(writer(at("pool"), "writer-request.txt", js(FRAMES), instr=INSTR[:1]),
                      "instruction files differ"),
                judge(at("rounds0"), 0, 0, 2, instr=INSTR[::-1])[0] == 0)


@case("record: no transcript, a reply that is not the transcript's message, and a run already recorded are refused")
def _():
    c = at("rounds0")
    aid = transcript(c, prompts(c, 0)[0], GOOD_PICK)
    before = files(c)
    none = give(c, judge_args(0, 0), "a99999", GOOD_PICK)
    path = give(c, judge_args(0, 0), "../t/agent-" + aid, GOOD_PICK)
    differs = give(c, judge_args(0, 0), aid, "  " + GOOD_PICK)
    same = files(c) == before
    good = give(c, judge_args(0, 0), aid, GOOD_PICK)
    before = files(c)
    again = give(c, judge_args(0, 1), aid, GOOD_PICK)
    return each(refused(none, "no transcript for this agent id"), refused(path, "not a plain name"),
                refused(differs, "the reply file differs"), same, good[0] == 0,
                refused(again, "already in the ledger"), files(c) == before)


def elsewhere(c, args, aid, answer, where):
    """The refusal of an agent started on another of the test's prompts; nothing may be written."""
    before = files(c)
    return (refused(give(c, args, aid, answer), f"started on the prompt of {where}: record it there")
            and files(c) == before)


@case("record: an agent started on another prompt of the test is refused here and recorded under its own")
def _():
    c = at("caught")
    void(judge(c, 1, 0, 2, tools=("Bash",)))
    aid = transcript(c, prompts(c, 1)[5], GOOD_PICK)
    other = transcript(c, prompts(c, 0)[3], GOOD_PICK)
    asked = transcript(c, read(c.w("writer-request.txt")), GOOD_PICK)
    checked = transcript(c, read(c.w("checker-request-1.txt")), GOOD_PICK)
    broken = transcript(c, prompts(c, 1)[6], GOOD_PICK, change=lack_effort)
    return each(elsewhere(c, judge_args(1, 1), aid, GOOD_PICK, "frame 1, round 5"),
                elsewhere(c, judge_args(1, 0, attempt=2), aid, GOOD_PICK, "frame 1, round 5"),
                elsewhere(c, judge_args(1, 1), other, GOOD_PICK, "frame 0, round 3"),
                elsewhere(c, judge_args(1, 1), asked, GOOD_PICK, "writer-request.txt"),
                elsewhere(c, judge_args(1, 1), checked, GOOD_PICK, "checker-request-1.txt"),
                elsewhere(c, judge_args(1, 1), broken, GOOD_PICK, "frame 1, round 6"),
                give(c, judge_args(1, 5), aid, GOOD_PICK) == (0, "valid pick 2\n"))


@case("record: the writer's, the checker's and the dry runs' commands refuse an agent of another prompt too")
def _():
    c = at("pool")
    ok(writer(c, "writer-request.txt", js(list(SHORT.values()))))
    lists(c)
    retry = transcript(c, read(c.w("writer-retry-request-1.txt")), js([{"frame": 1, "text": FRAMES[1]}]))
    c2 = at("rounds0")
    aid = transcript(c2, prompts(c2, 0)[0], GOOD_PICK)
    return each(elsewhere(c, ["frames", "verdicts", "--request", "checker-request-1.txt"], retry, "x",
                          "writer-retry-request-1.txt"),
                elsewhere(c2, ["dry-record", "--role", "judge"], aid, GOOD_PICK, "frame 0, round 0"))


@case("record: a miss recorded under another round to free its own cannot be: score stops, or counts that miss")
def _():
    c = at("rounds0")
    miss = js({"pick": pick_for(c, 0, False), "reason": "x"})
    aid = transcript(c, prompts(c, 0)[0], miss)
    tried = give(c, judge_args(0, 5), aid, miss)
    swapped, honest = fork(c), fork(c)
    play(swapped, 0, range(8))
    ok(give(honest, judge_args(0, 0), aid, miss))
    play(honest, 0, range(8), skip=(0,))
    out = scored(score(honest, 0))
    return each(refused(tried, "frame 0, round 0"), stops(score(swapped, 0), "not in the ledger exactly once"),
                out["H"] == "7", out["void first attempts"] == "0")


@case("record: a first message that is none of the test's prompts is void, a dry prompt's too")
def _():
    c = at("rounds0")
    out = [void(dorun(c, judge_args(0, r), p, GOOD_PICK), "the first user message is not the prompt")
           for r, p in enumerate((prompts(c, 0)[0] + " ", "a task of another kind", read(c.w("dry-judge-prompt.txt"))))]
    return each(*out, [r["status"] for r in c.ledger()[-3:]] == ["void"] * 3)


@case("dry-record: a dry run is no prompt of the test, before the draw and after it")
def _():
    c, c2 = at("dry"), at("rounds0")
    return each(*(ok(dry_run(x, role)) == "valid\n" for x in (c, c2) for role in m.ROLES),
                not {m.sha_text(read(c2.w(n))) for n in m.DRY_FILES.values()} & set(m.test_prompts(c2.W)))


@case("record: the reply file is compared as it stands: a carriage return of the message is kept, one added refused")
def _():
    c = at("rounds0")
    answer = GOOD_PICK.replace(" ", "\r\n")
    good = judge(c, 0, 0, 2, answer=answer)
    return each(good == (0, "valid pick 2\n"), c.ledger()[-1]["reply"] == answer,
                refused(judge(c, 0, 1, 2, answer=GOOD_PICK + "\n", reply=GOOD_PICK + "\r\n"), "the reply file differs"))


@case("record: every row holds the hash of its prompt and of its reminders, and the counts say how many differ")
def _():
    c = at("rounds0")
    a = judge(c, 0, 0, pick_for(c, 0, True), reminder="other names")
    rows = c.ledger()
    play(c, 0, range(9), skip=(0,))
    out = scored(score(c, 0))
    return each(a[0] == 0, rows[-1]["prompt_sha256"] == m.sha_text(prompts(c, 0)[0]),
                rows[-1]["reminder_sha256"] == m.sha_text("other names"),
                {r["reminder_sha256"] for r in rows[:-1]} == {m.sha_text("a reminder")},
                out["reminder rows"] == "2 distinct", c.frames["reminder rows"] == "1 distinct",
                all(r[k] for r in rows for k in ("time", "agent_id", "request")))


@case("record: a note the harness gives before the first turn counts among the reminders; the counts show it")
def _():
    c = at("rounds0")
    text = "A note before the prompt."
    ok(judge(c, 0, 0, pick_for(c, 0, True), change=lambda rows: rows.insert(0, note(text, isMeta=True))))
    ok(judge(c, 0, 1, pick_for(c, 1, True), change=lambda rows: rows.insert(2, note("Another.", isMeta=True))))
    play(c, 0, range(9), skip=(0, 1))
    hashes = [r["reminder_sha256"] for r in c.ledger() if r["purpose"] == "judge"]
    return each(hashes[0] == m.sha_text(text + "\na reminder"), hashes[1] == m.sha_text("a reminder\nAnother."),
                set(hashes[2:]) == {m.sha_text("a reminder")},
                scored(score(c, 0))["reminder rows"] == "3 distinct")


@case("run: attempt 2 only after a void attempt 1, and each attempt once")
def _():
    c = at("rounds0")
    early = judge(c, 0, 0, 2, attempt=2)
    first, second = judge(c, 0, 0, 2, tools=("Bash",)), judge(c, 0, 0, 2, attempt=2)
    ok(judge(c, 0, 1, 2))
    return each(refused(early, "attempt 2 only"), void(first), second[0] == 0,
                refused(judge(c, 0, 0, 2, attempt=2), "already recorded"),
                refused(judge(c, 0, 0, 2), "already recorded"), refused(judge(c, 0, 1, 2, attempt=2), "attempt 2 only"),
                refused(judge(c, 0, 0, 2, attempt=3), "attempt is 1 or 2"),
                refused(judge(c, 0, 0, 2, run=0), "attempt is 1 or 2"),
                refused(dorun(c, judge_args(0, 20), "x", "x"), "attempt is 1 or 2"))


@case("run: the prompt is the one rebuilt from the pinned files, not the copy that rounds wrote")
def _():
    c = at("rounds0")
    good = prompts(c, 0)[0]
    edit_json(c.w("prompts-frame0.json"), lambda p: p[0].update(prompt="an edited prompt"))
    copied = judge(c, 0, 0, 2)
    os.remove(c.w("prompts-frame0.json"))
    return each(void(copied, "first user message"),
                dorun(c, judge_args(0, 0, 2), good, GOOD_PICK)[0] == 0)


# ----------------------------------------------------------------------------- 17.7.5 when a run may be run again
@case("re-run: allowed with an infrastructure stop of the run before and a merged deviation that names it")
def _():
    c = at("allowed0")
    n = len(c.stopped())
    res = judge(c, 0, 0, 2, run=2, deviation=8)
    return each(res[0] == 0, c.ledger()[-1]["run"] == 2, len(c.stopped()) == n)


@case("re-run: refused without a stop, whatever deviation there is; a refusal is not a stop")
def _():
    c = at("rounds0")
    deviate(c, ALLOWED)
    slips = [judge(c, 0, 0, 2, attempt=2), give(c, judge_args(0, 0), "a99999", "x"), judge(c, 0, 0, 2, reply="x"),
             with_t(c, "score", "--frame", 0, "--run", "x")]
    return each(*(refused(r) for r in slips), not c.stopped(),
                refused(judge(c, 0, 0, 2, run=2, deviation=8), "only after a stop in the infrastructure"))


@case("re-run: a stop of another kind permits none")
def _():
    c = at("rounds0")
    deviate(c, ALLOWED)
    ok(judge(c, 0, 0, 2))
    edit_rows(c.w("ledger.jsonl"), lambda r: r[-1].update(reply="x"))
    stop = score(c, 0)
    edit_rows(c.w("ledger.jsonl"), lambda r: r[-1].update(reply=js({"pick": 2, "reason": "invented"})))
    return each(stops(stop, "reply differs"), [s["kind"] for s in c.stopped()] == ["other"],
                refused(judge(c, 0, 0, 2, run=2, deviation=8), "only after a stop in the infrastructure"))


@case("re-run: the stop must be of the same frame and of the run just before")
def _():
    out = []
    for change, run in (({"frame": 1}, 2), ({"run": 3}, 2), ({}, 3)):
        c = at("allowed0")
        deviate(c, f"8. **Invented: frame 0, run {run}.**")
        edit_rows(c.w("stops.jsonl"), lambda r: r[0].update(change))
        out.append(refused(judge(c, 0, 0, 2, run=run, deviation=8), "only after a stop in the infrastructure"))
    return each(*out)


@case("re-run: refused without --deviation, or when origin/main's section of deviations does not hold it")
def _():
    c = at("stopped0")

    def tried(line, words, merged=True, deviation=8):
        x = fork(c)
        if line:
            deviate(x, line, merged)
        return refused(judge(x, 0, 0, 2, run=2, deviation=deviation), words)
    not_there, not_said = "deviation 8 is not in", "does not hold 'frame 0, run 2'"
    none, bare = fork(c), fork(c)
    commit(none.repo, PREREG_PATH, "# Prereg\n\n8. **frame 0, run 2.**\n")
    git("-C", bare.repo, "rm", "-q", PREREG_PATH)
    commit(bare.repo, "x", "x")
    return each(tried(ALLOWED, "only under a deviation (--deviation)", deviation=None), tried(None, not_there),
                tried(ALLOWED, not_there, merged=False), tried("18" + ALLOWED[1:], not_there),
                tried("8. frame 0, run 2, with no heading.", not_there),
                tried(None, "deviation 1 is not in", deviation=1),
                tried(None, "deviation 9 is not in", deviation=9), tried(None, "deviation 7 does not", deviation=7),
                *(tried(f"8. **{t}**", not_said) for t in (
                    "frame 1, run 2", "frame 0, run 3", "frame 0, run 20", "frame 10, run 2", "run 2 of frame 0",
                    "frame 0 stopped; frame 1, run 2")),
                *(tried(t, not_said) for t in (
                    "8. **Invented.** Text.\n   frame 0, run 2",
                    "8. **Invented: another matter.** This does not allow frame 0, run 2.",
                    "8. **Invented.** It says **frame 0, run 2** here.")),
                refused(judge(none, 0, 0, 2, run=2, deviation=8), "no section of deviations"),
                refused(judge(bare, 0, 0, 2, run=2, deviation=8), "has no research/battery2/PREREG.md"))


@case("re-run: a run is closed once a later run of the frame has a recorded round")
def _():
    c = at("allowed0")
    ok(judge(c, 0, 0, 2, run=2, deviation=8))
    complete(c, c.lost)
    named = give(c, judge_args(0, 0), c.lost, js({"pick": 1, "reason": "x"}))
    return refused(named, "run 1 of frame 0 is closed")


@case("re-run: refused while the run before can go on, its stop put right: answered rounds are not run again")
def _():
    c = frame0(range(9), skip=(19,))
    stop_for_a_time(c, 0, c.t(c.ledger()[-1]["agent_id"]), lack_effort)      # a stop that names no agent
    deviate(c, ALLOWED)
    n = len(c.ledger())
    new = transcript(c, prompts(c, 0)[0], GOOD_PICK)
    early = give(c, judge_args(0, 0, 1, 2, 8), new, GOOD_PICK)
    os.remove(c.t(new))
    return each(refused(early, "run 1 of frame 0 can go on"), len(c.ledger()) == n,
                judge(c, 0, 19, pick_for(c, 19, False))[0] == 0,
                scored(score(c, 0))["H"] == "9")


@case("score: the other runs of the frame are printed with what they hold")
def _():
    c = scored_twice()
    return each("\nrun 2 of this frame: scored, H 3\n" in score(c, 0, 1)[1],
                "\nrun 1 of this frame: scored, H 9\n" in score(c, 0, 2)[1])


def stop_for_a_time(c, k, path, change):
    """A stop that score finds in frame k's run 1 in a file that is then put back as it was."""
    text = read(path)
    edit_rows(path, change)
    assert stops(score(c, k))
    write(path, text)


def complete(c, agent_id):
    """The transcript catches up with the work: the field it lacked is there."""
    edit_rows(c.t(agent_id), lambda r: r[-1].update(effort="medium"))


@case("stopped run: while the agent an infrastructure stop names is not recorded, no other agent is, for any round")
def _():
    c = at("stopped0")
    before = files(c)
    said = (f"run 1 of frame 0 stopped on agent {c.lost}: record that agent once its cause is put right, or go on only "
            "as the next run, under a deviation")
    out = [refused(judge(c, 0, r, 2), said) for r in (0, 7)]
    complete(c, c.lost)
    return each(*out, refused(judge(c, 0, 0, 2), said), files(c) == before)


@case("stopped run: the named agent is recorded once its transcript is complete, and the run goes on to its score")
def _():
    c = at("rounds0")
    answer = js({"pick": pick_for(c, 0, True), "reason": "x"})
    aid = transcript(c, prompts(c, 0)[0], answer, change=lack_effort)
    early = [give(c, judge_args(0, 0), aid, answer) for _ in range(2)]
    complete(c, aid)
    late = give(c, judge_args(0, 0), aid, answer)
    play(c, 0, range(8), skip=(0,))
    out = score(c, 0)
    return each(*(stops(e, "effort") for e in early), late[0] == 0, c.ledger()[-20]["agent_id"] == aid, out[0] == 0,
                scored(out)["H"] == "8")


@case("stopped run: with an agent awaited another is refused before anything can stop, so no stop names it")
def _():
    c = at("caught")
    path = c.t([r for r in c.ledger() if r["purpose"] == "judge"][0]["agent_id"])
    text = read(path)
    edit_rows(path, lack_effort)
    aid = transcript(c, prompts(c, 1)[0], GOOD_PICK)
    first = give(c, judge_args(1, 0), aid, GOOD_PICK)
    before = files(c)
    late = transcript(c, prompts(c, 1)[0], GOOD_PICK)
    second = give(c, judge_args(1, 0), late, GOOD_PICK)
    same = files(c) == before
    os.remove(c.t(late))                       # in the test it would stop the score: here only the awaited one counts
    write(path, text)
    named = give(c, judge_args(1, 0), aid, GOOD_PICK)
    play(c, 1, range(8), skip=(0,))
    return each(stops(first, "effort"), refused(second, f"run 1 of frame 1 stopped on agent {aid}: "), same,
                [s["agent_id"] for s in c.stopped()] == [aid], named[0] == 0, score(c, 1)[0] == 0)


@case("stopped run: a stop of kind other holds nothing up: the same command, put right, is recorded")
def _():
    c = at("caught")
    aid = transcript(c, prompts(c, 1)[0], GOOD_PICK)
    reply = os.path.join(c.base, "reply.txt")
    write(reply, GOOD_PICK)
    slip = cli(c, *judge_args(1, 0), "--agent-id", aid, "--reply-file", reply, "--transcripts", c.base)
    other = fork(c)
    good = give(c, judge_args(1, 0), aid, GOOD_PICK)
    play(c, 1, range(8), skip=(0,))
    # the accounting is what stands behind it: another agent in the first one's place leaves a transcript unrecorded
    play(other, 1, range(8))
    return each(stops(slip, "a recorded run has no transcript"),
                [(s["kind"], s["agent_id"]) for s in other.stopped()] == [("other", aid)], good[0] == 0,
                score(c, 1)[0] == 0, stops(score(other, 1), "not in the ledger exactly once"))


@case("re-run: refused while the agent the run before stopped on can be recorded there, its transcript complete since")
def _():
    c = at("rounds0")
    answer = js({"pick": pick_for(c, 0, True), "reason": "x"})
    aid = transcript(c, prompts(c, 0)[0], answer, change=lack_effort)
    assert stops(give(c, judge_args(0, 0), aid, answer), "effort")
    deviate(c, ALLOWED)
    complete(c, aid)
    new = transcript(c, prompts(c, 0)[0], GOOD_PICK)
    before = files(c)
    early = give(c, judge_args(0, 0, 1, 2, 8), new, GOOD_PICK)
    same = files(c) == before
    os.remove(c.t(new))
    there = give(c, judge_args(0, 0), aid, answer)
    play(c, 0, range(8), skip=(0,))
    return each(refused(early, f"run 1 stopped on agent {aid}, whose transcript now reads fine: record it in run 1"),
                same, there[0] == 0, scored(score(c, 0))["H"] == "8")


@case("stopped run: a stop that names no agent holds nothing up")
def _():
    c = frame0(range(8), skip=(19,))
    stop_for_a_time(c, 0, c.t(c.ledger()[-1]["agent_id"]), lack_effort)
    return each([(s["kind"], s["agent_id"]) for s in c.stopped()] == [("infrastructure", None)],
                judge(c, 0, 19, 2)[0] == 0)


@case("stopped run: a stop in one frame's run 1 does not hold up another frame's run 1")
def _():
    c = at("stopped0")
    deviate(c, ALLOWED)
    play(c, 0, range(8), run=2, deviation=8)
    ok(score(c, 0, 2))
    ok(rounds(c, 1))
    return each([(s["frame"], s["run"], s["agent_id"]) for s in c.stopped()] == [(0, 1, c.lost)],
                judge(c, 1, 0, 2) == (0, "valid pick 2\n"))


@case("stopped run: the next run, under a deviation, goes on through its 20 rounds and is scored")
def _():
    c = at("allowed0")
    first = judge(c, 0, 0, pick_for(c, 0, True), run=2, deviation=8)
    play(c, 0, range(8), run=2, deviation=8, skip=(0,))
    return each(first[0] == 0, scored(score(c, 0, 2))["H"] == "8")


def scored_twice():
    """Run 1 of frame 0 scored with 9 hits; then a stop in the infrastructure in it (a transcript that lacked a field
    for a time); run 2, under a deviation, with 3 hits."""
    if "twice" not in BUILT:
        c = at("played0")
        stop_for_a_time(c, 0, c.t(c.ledger()[-1]["agent_id"]), lack_effort)
        deviate(c, ALLOWED)
        play(c, 0, range(3), run=2, deviation=8)
        BUILT["twice"] = c
    return fork(BUILT["twice"])


@case("decision: the lowest-numbered run with 20 scored rounds decides, in whatever order the runs are scored")
def _():
    a, b = scored_twice(), scored_twice()
    one, two = score(a, 0, 1), score(a, 0, 2)
    late, early = score(b, 0, 2), score(b, 0, 1)
    sa, sb = (json.loads(read(x.w("scores.json")))["0"] for x in (a, b))
    return each(scored(one)["verdict"] == "caught", scored(two)["H"] == "3", two == late, one == early, sa == sb,
                two[0] == 0, "decision stands from run 1: caught (this run is later)" in two[1],
                (sa["run"], sa["H"], sa["verdict"]) == (1, 9, "caught"),
                sa["later"] == [{"run": 2, "H": 3, "verdict": "null: frame 0 not caught"}], rounds(a, 1)[0] == 0,
                sa["ledger_sha256"] == ct.file_sha(a.w("ledger.jsonl")) == scored(one)["ledger-sha256"])


@case("score: twice with nothing new gives the same answer and the same record")
def _():
    c = at("played0")
    one, before = score(c, 0), files(c)
    return each(score(c, 0) == one, files(c) == before)


@case("run: the fourth void first attempt stops the run at once; what is still given is recorded, and stops again")
def _():
    c = at("rounds0")
    res = [judge(c, 0, r, 1, tools=("Bash",)) for r in range(4)]
    n = len(c.ledger())
    late = [judge(c, 0, 4, 2), judge(c, 0, 0, 2, attempt=2)]
    recorded = len(c.ledger()) - n
    deviate(c, ALLOWED)
    play(c, 0, range(8), run=2, deviation=8)
    few = frame0(range(6), doubles=(18, 19))                 # 4 voids, 2 of them first attempts
    return each(scored(score(few, 0))["double voids"] == "2", not few.stopped(), *(void(r) for r in res[:3]),
                *(stops(r, "more than 3 rounds void") for r in (res[3], *late)),
                recorded == 2, [s["kind"] for s in c.stopped()] == ["infrastructure"] * 3,
                scored(score(c, 0, 2))["H"] == "8")


@case("decision: a run stopped by voids is passed over and the re-run decides")
def _():
    c = at("rounds0")
    play(c, 0, range(20), voids=(0, 1, 2, 3))
    stop = score(c, 0)
    deviate(c, ALLOWED)
    play(c, 0, range(8), run=2, deviation=8)
    out = score(c, 0, 2)
    sc = json.loads(read(c.w("scores.json")))["0"]
    return each(stops(stop, "more than 3 rounds void"), c.stopped()[0]["kind"] == "infrastructure",
                scored(out)["verdict"] == "caught", "decision stands" not in out[1], (sc["run"], sc["H"]) == (2, 8),
                rounds(c, 1)[0] == 0)


# ----------------------------------------------------------------------------- accounting after a stop
@case("accounting: after an infrastructure stop, the re-run is scored and the stopped transcript is not counted")
def _():
    c = at("allowed0")
    play(c, 0, range(8), run=2, deviation=8)
    out = scored(score(c, 0, 2))
    return each(out["H"] == "8", out["verdict"] == "caught", os.path.exists(c.t(c.lost)),
                all(r["agent_id"] != c.lost for r in c.ledger()), rounds(c, 1)[0] == 0)


@case("accounting: instruction files that differ are such a stop too")
def _():
    c = at("rounds0")
    assert stops(judge(c, 0, 0, 1, instr=INSTR[:1]), "instruction files differ")
    deviate(c, ALLOWED)
    play(c, 0, range(8), run=2, deviation=8)
    return scored(score(c, 0, 2))["H"] == "8"


def account_words(c, change=None, stray=False):
    if change:
        edit_rows(c.w("stops.jsonl"), lambda r: r[0].update(change) or [r[0].pop(k) for k, v in change.items()
                                                                       if v == "absent"])
    if stray:
        transcript(c, prompts(c, 0)[1], GOOD_PICK)
    return stops(score(c, 0, 2), "not in the ledger exactly once")


@case("accounting: a stop of kind other, one that names no agent or another agent, exempts nothing")
def _():
    c = at("allowed0")
    play(c, 0, range(8), run=2, deviation=8)
    good = score(fork(c), 0, 2)
    return each(good[0] == 0, account_words(fork(c), {"kind": "other"}), account_words(fork(c), {"agent_id": None}),
                account_words(fork(c), {"agent_id": "absent"}), account_words(fork(c), {"agent_id": "a99999"}),
                account_words(fork(c), stray=True))


@case("accounting: a stop written by hand that names a transcript which reads fine exempts nothing")
def _():
    c = at("allowed0")
    play(c, 0, range(8), run=2, deviation=8)
    healthy = transcript(c, prompts(c, 0)[3], GOOD_PICK)
    edit_rows(c.w("stops.jsonl"), lambda r: r.append({**r[0], "run": 2, "agent_id": healthy}))
    named = stops(score(c, 0, 2), "not in the ledger exactly once")
    write(c.w("dry-instructions.json"), "[]")
    inp = {"rule": read(c.rule)}
    return each(named, not m.stops_again(c.W, c.t(healthy), inp), m.stops_again(c.W, c.t(c.lost), inp))


@case("accounting: a run that a stop of kind other left out of the ledger still stops the score")
def _():
    c = at("played0")
    set_rule(c, [("judge-effort", "low")], replace=("judge-effort",))
    res = judge(c, 0, 0, 1)
    set_rule(c, [("judge-effort", "medium")], replace=("judge-effort",))
    return each(stops(res, "judge-effort"), c.stopped()[0]["agent_id"] == f"a{IDS[0]:05d}",
                stops(score(c, 0), "not in the ledger exactly once"))


# ----------------------------------------------------------------------------- 17.6, 17.7 scoring and order
def frame0(hits, **kw):
    c = at("rounds0")
    play(c, 0, hits, **kw)
    return c


def frame1(hits, **kw):
    c = at("caught")
    play(c, 1, hits, **kw)
    return c


@case("score: frame 0 with 7 hits is caught; with 6 it is null, and frame 1 is refused")
def _():
    c, c2 = frame0(range(7)), frame0(range(6))
    seven, six = score(c, 0), score(c2, 0)
    out = scored(seven)
    return each(seven[0] == 0, out["H"] == "7", out["verdict"] == "caught", null(six, "frame 0 not caught"),
                scored(six)["H"] == "6", rounds(c, 1)[0] == 0, refused(rounds(c2, 1), "not scored caught"))


@case("score: a longer frame with 7 hits fails and the next is judged")
def _():
    c = frame1(range(7))
    res = score(c, 1)
    return each(res[0] == 0, scored(res)["verdict"] == "judge can tell (fails)", "frame test passed" not in res[1],
                "null" not in res[1], rounds(c, 2)[0] == 0)


@case("score: a longer frame with 6 hits passes, with its label; no other frame is judged after it")
def _():
    c = frame1(range(6))
    res = score(c, 1)
    return each(res[0] == 0, scored(res)["verdict"] == "passes",
                "\nframe test passed: judge claude-opus-5-6, 20 rounds, 6 hits (frame 0: 9)\n" in res[1],
                refused(rounds(c, 2), "has passed"), refused(rounds(c, 0), "has passed"))


@case("score: a double void is a miss for frame 0 and a hit for a longer frame")
def _():
    out, out1 = scored(score(frame0(range(6), doubles=(19,)), 0)), scored(score(frame1(range(6), doubles=(19,)), 1))
    return each(out["H"] == "6", out["double voids"] == "1", out["void first attempts"] == "1", out1["H"] == "7",
                out1["verdict"] == "judge can tell (fails)")


@case("score: 3 void first attempts, run again, are scored by the second attempt; 4 stop")
def _():
    c, c4 = frame0(range(8), voids=(0, 10, 19)), frame0(range(8), voids=(0, 5, 10, 19))
    out, res = scored(score(c, 0)), score(c4, 0)
    return each(out["void first attempts"] == "3", out["double voids"] == "0", out["H"] == "8",
                stops(res, "void infrastructure"), c4.stopped()[-1]["kind"] == "infrastructure",
                not os.path.exists(c4.w("scores.json")))


@case("score: rounds still to run, and a void round without its second attempt, are listed and nothing is written")
def _():
    c = frame0(range(8), skip=(4, 7))
    void(judge(c, 0, 4, 1, tools=("Bash",)))
    before = files(c)
    return each(ends(score(c, 0), 5, "to do: ", "rounds to run: 2 (4, 7)"), files(c) == before,
                refused(score(c, 0, 2), "run 2 of frame 0 has no recorded round"))


@case("score: a run left out of the ledger stops, of this frame or another, a request or a dry prompt")
def _():
    out = []
    for name in (None, "writer-request.txt", "checker-request-1.txt", "dry-judge-prompt.txt"):
        c = at("played0")
        transcript(c, read(c.w(name)) if name else prompts(c, 0)[3], GOOD_PICK)
        out.append(stops(score(c, 0), "not in the ledger exactly once") and c.stopped()[0]["kind"] == "other")
    c = at("caught")
    rnd = prompts(c, 1)[0]
    transcript(c, rnd, GOOD_PICK)
    return each(*out, stops(score(c, 0), "not in the ledger exactly once"))


@case("score: a recorded judge run without its transcript stops, and the stop permits no re-run")
def _():
    c = at("played0")
    os.remove(c.t(c.ledger()[-1]["agent_id"]))
    return each(stops(score(c, 0), "no transcript"), c.stopped()[0]["kind"] == "other")


@case("score: the transcripts are read again: a status, a reply, a prompt or an answer edited since stops")
def _():
    def edited(change, words, transcript_too=None):
        c = at("played0")
        row = c.ledger()[-1]
        edit_rows(c.w("ledger.jsonl"), change)
        if transcript_too:
            edit_rows(c.t(row["agent_id"]), transcript_too)
        return stops(score(c, 0), words) and c.stopped()[0]["kind"] == "other"
    other = js({"pick": 5, "reason": "edited"})
    return each(edited(lambda r: r[-1].update(status="void"), "transcripts disagree"),
                edited(lambda r: r[-1].update(reply=other), "reply differs"),
                edited(lambda r: None, "reply differs",
                       lambda r: r[-1]["message"]["content"][0]["input"].update(message=other)),
                edited(lambda r: r[-1].update(prompt_sha256=m.sha_text("other")), "the rebuilt prompt disagree",
                       lambda r: r[0]["message"].update(content="other")),
                edited(lambda r: None, "transcripts disagree", lambda r: r[-1].update(effort="high")))


@case("score: the instruction files of the recorded runs are compared again")
def _():
    c = at("played0")
    edit_rows(c.t(c.ledger()[-1]["agent_id"]), lambda r: r[2]["attachment"]["files"].pop())
    return stops(score(c, 0), "instruction files differ")


@case("score: the threshold is recomputed from frame_power.py")
def _():
    c = at("played0")
    saved = m.fp.ALPHA
    try:
        m.fp.ALPHA = 0.05
        res = score(c, 0)
    finally:
        m.fp.ALPHA = saved
    return each(stops(res, "the threshold recomputed"), m.threshold() == 7)


@case("score: H counts the picks at the trick's positions; no clue text enters it")
def _():
    pos = [0, 1, 2, 3, 4] * 4
    picks = {(r, 1): pos[r] + 1 if r < 5 else (pos[r] + 1) % 5 + 1 for r in range(20)}
    return each(m.count_hits(picks, pos, 0) == (5, 0),
                m.count_hits({**picks, (0, 1): None, (0, 2): 1}, pos, 0) == (5, 0),
                m.count_hits({**picks, (0, 1): None, (0, 2): None}, pos, 0) == (4, 1),
                m.count_hits({**picks, (9, 1): None, (9, 2): None}, pos, 2) == (6, 1))


@case("score: a real clue picked is a miss though it reads word for word like the frame, and the trick is a hit")
def _():
    c = frame0(range(7))
    pre = FRAMES[0].split("{topic}")[0]
    texts = [[ln.split(". ", 1)[1] for ln in p.splitlines() if ". " in ln] for p in prompts(c, 0)]
    picked = [texts[r["round"]][json.loads(r["reply"])["pick"] - 1] for r in c.ledger() if r["purpose"] == "judge"]
    tricks = {FRAMES[0].replace("{topic}", x) for x in TOPICS}
    return each(all(bk.norm(q).startswith(bk.norm(pre)) for q in picked), sum(q in tricks for q in picked) == 7,
                scored(score(c, 0))["H"] == "7")


@case("score: H of 0 or 1 is noted for the owner and changes no verdict; H of 2 is not")
def _():
    one, two = score(frame1(range(1)), 1), score(frame1(range(2)), 1)
    return each("note: H is 1 of 20" in one[1], scored(one)["verdict"] == "passes", "note: " not in two[1])


@case("order: frame 0 first, then 1, 2, 3, each after the one before failed; at the last the null")
def _():
    c = at("record2")
    early = [rounds(c, k) for k in (1, 2, 3)]
    c = at("caught")
    skip = [rounds(c, 2), rounds(c, 3)]
    unscored = refused(rounds(fork(c), 2), "an earlier kept longer frame was not scored as failing")
    codes = []
    for k in (1, 2, 3):
        ok(rounds(c, k))
        play(c, k, range(8))
        codes.append(score(c, k))
    return each(*(refused(r, "not scored caught") for r in early), *(refused(r, "earlier kept longer") for r in skip),
                unscored, codes[0][0] == codes[1][0] == 0, null(codes[2], "no longer frame passed"),
                scored(codes[2])["verdict"] == "judge can tell (fails)", rounds(c, 0)[0] == 0)


@case("order: run and score hold it too, not only rounds")
def _():
    c = at("rounds0")
    return each(refused(dorun(c, judge_args(1, 0), "x", "x"), "not scored caught"),
                refused(score(c, 1), "not scored caught"))


@case("order: the verdicts come from the ledger and the transcripts, not from scores.json")
def _():
    c, c2 = frame0(range(6)), at("caught")
    write(c.w("scores.json"), js({"0": {"run": 1, "H": 20, "verdict": "caught"}}))
    os.remove(c2.w("scores.json"))
    return each(refused(rounds(c, 1), "not scored caught"), rounds(c2, 1)[0] == 0)


@case("order: a frame not kept is refused, and the frames kept are judged round it")
def _():
    c, res = flow([ALL], struck=(1, 3))
    c.frames = parsed(ok(res))
    st_record2(c)
    ok(rounds(c, 0))
    play(c, 0, range(9))
    ok(rounds(c, 2))
    play(c, 2, range(8))
    return each(refused(rounds(c, 1), "frame 1 is not kept"), null(score(c, 2), "no longer frame passed"))


@case("rounds: one trick at its position, 80 distinct drawn clues in draw order, no undrawn clue")
def _():
    c = at("rounds0")
    clue = {g["id"]: g["clue"] for g in GOOD}
    drawn, order, pos = m.draw(sorted(clue), TOPICS, c.shas[1])
    out, reals = [], []
    for r, p in enumerate(prompts(c, 0)):
        lines = p.removeprefix("Invented judge prompt.\n").removesuffix("\nEnd.\n").split("\n")
        qs = [ln.split(". ", 1)[1] for ln in lines]
        out += [[ln.split(". ", 1)[0] for ln in lines] == ["1", "2", "3", "4", "5"],
                qs.pop(pos[r]) == FRAMES[0].replace("{topic}", order[r])]
        reals += qs
    return each(*out, reals == [clue[i] for i in drawn], len(set(reals)) == 80)


@case("rounds: every label of the record of 17.8.2 is compared")
def _():
    out = []
    for label, value in (("seed-commit", "0" * 40), ("drawn-sha256", "0" * 64), ("pool-file-2-sha256", "0" * 64),
                         ("pool-file-4-sha256", "0" * 64), ("pool-count", "89"), ("frame-0-sha256", "0" * 64),
                         ("frame-3-sha256", "0" * 64), ("judge-model", "claude-sonnet-5-5"), ("judge-effort", "low"),
                         ("threshold", "8"), ("verdicts-sha256", "0" * 64), ("norm-mode", "other"),
                         ("dry-baseline-sha256", "0" * 64), ("judge-prompt-sha256", "0" * 64)):
        for lines in ([(label, value)], []):
            c = at("record2")
            set_rule(c, lines, replace=(label,))
            out.append(stops(rounds(c, 0), label))
    return each(*out)


@case("rounds: a frame file edited since, or a frame recorded that is not kept, stops")
def _():
    c = at("record2")
    write(c.w("frame-1.txt"), pad(FRAMES[1], 1))
    c2, res = flow([ALL], struck=(3,))
    c2.frames = {**parsed(ok(res)), "frame-3-sha256": "0" * 64}
    st_record2(c2)
    return each(stops(rounds(c, 0), "frame-1-sha256"), stops(rounds(c2, 0), "records a frame not kept"))


def judged_by_any(c, words):
    """The four commands that rest on the frames kept all stop, and the stops permit no re-run."""
    res = [rounds(c, 0), dorun(c, judge_args(0, 0), "x", "x"), score(c, 0),
           with_t(c, "template", "--file", c.w("frame-0.txt"), "--null-route")]
    return all(stops(r, words) for r in res) and [s["kind"] for s in c.stopped()] == ["other", "other"]


@case("frames kept: a frame file changed after finish stops, though the record was made from the changed file")
def _():
    out = []
    for text in (FRAMES[1] + "\n", FRAMES[0]):
        c = at("frames")
        write(c.w("frame-1.txt"), text)
        c.frames["frame-1-sha256"] = ct.file_sha(c.w("frame-1.txt"))
        st_record2(c)
        out.append(judged_by_any(c, "frame-1.txt is not the file that finish wrote"))
    return each(*out, rounds(at("record2"), 0)[0] == 0)


@case("frames kept: a text the frames log never accepted stops, though frames-kept.json was changed with it")
def _():
    c = at("frames")
    write(c.w("frame-1.txt"), FRAMES[0])
    c.frames["frame-1-sha256"] = ct.file_sha(c.w("frame-1.txt"))
    edit_json(c.w("frames-kept.json"), lambda k: k["sha256"].update({"1": c.frames["frame-1-sha256"]}))
    st_record2(c)
    return judged_by_any(c, "the text that the frames log accepted for frame 1")


@case("frames kept: a struck frame put back, or a kept one taken out, stops")
def _():
    c, res = flow([ALL], struck=(3,))
    c.frames = parsed(ok(res))
    write(c.w("frame-3.txt"), FRAMES[3])
    c.frames["frame-3-sha256"] = ct.file_sha(c.w("frame-3.txt"))
    edit_json(c.w("frames-kept.json"), lambda k: (k["kept"].append(3),
                                                  k["sha256"].update({"3": c.frames["frame-3-sha256"]})))
    st_record2(c)
    c2 = at("frames")
    del c2.frames["frame-1-sha256"]
    edit_json(c2.w("frames-kept.json"), lambda k: k["kept"].remove(1))
    st_record2(c2)
    return each(*(judged_by_any(x, "the frames that the frames log keeps") for x in (c, c2)))


@case("rounds: a later commit on origin/main that keeps the topics record changes nothing")
def _():
    c = at("record2")
    commit(c.repo, RULE_PATH, read(os.path.join(c.repo, RULE_PATH)) + "More.\n")
    return rounds(c, 0)[0] == 0


# ----------------------------------------------------------------------------- 17.8.3 template, 17.7.3 stopped
def template_cmd(c, path, *extra):
    return with_t(c, "template", "--file", path, *extra)


def pin_template(c, path):
    set_rule(c, [("template-sha256", ct.file_sha(path))], replace=("template-sha256",))


@case("template: the frame that passed, by the transcripts; anything else stops or is refused")
def _():
    c = frame1(range(4))
    f0, f1 = c.w("frame-0.txt"), c.w("frame-1.txt")
    unpinned = template_cmd(c, f1)
    pin_template(c, f1)
    good = template_cmd(c, f1)
    other = template_cmd(c, f0)
    route = template_cmd(c, f1, "--null-route")
    pin_template(c, f0)
    return each(stops(unpinned, "not template-sha256"), good == (0, f"template-sha256: {ct.file_sha(f1)}\n"),
                stops(other, "the template file is not"), refused(route, "no null route"),
                stops(template_cmd(c, f0), "frame-N-sha256 of the chosen frame"))


def null_route(c):
    pin_template(c, c.w("frame-0.txt"))
    return template_cmd(c, c.w("frame-0.txt"), "--null-route")


def two_kept():
    """Frames 0 and 1 kept, the others struck, frame 0 caught."""
    if "two" not in BUILT:
        c, res = flow([ALL], struck=(2, 3))
        c.frames = parsed(ok(res))
        st_record2(c)
        for step in (st_rounds0, st_played0, st_caught):
            step(c)
        BUILT["two"] = c
    return fork(BUILT["two"])


@case("template: frame 0 by the null route only after a null; a frame still to judge is none")
def _():
    said_no = "the test has not ended in a null"
    failed = two_kept()
    play(failed, 1, range(8), skip=(19,))
    open_yet = null_route(failed)
    ok(judge(failed, 1, 19, pick_for(failed, 19, False)))
    good = null_route(failed)
    bare = template_cmd(failed, failed.w("frame-0.txt"))
    pin_template(failed, failed.w("frame-1.txt"))
    other = template_cmd(failed, failed.w("frame-1.txt"), "--null-route")
    forged = at("caught")
    write(forged.w("scores.json"), js({"1": {"run": 1, "H": 0, "verdict": "passes"}, "0": {"verdict": "null"}}))
    return each(refused(null_route(at("rounds0")), said_no), refused(null_route(at("caught")), said_no),
                refused(null_route(forged), said_no), refused(open_yet, said_no),
                refused(null_route(frame1(range(8))), said_no),       # frames 2 and 3 are still to judge
                null_route(frame0(range(6)))[0] == 0, good[0] == 0, refused(bare, "null route was not given"),
                stops(other, "frame-N-sha256 of the chosen frame"))


@case("template: the hash of the template counts from its merge on, not from the working copy")
def _():
    c = frame0(range(6))
    f0 = c.w("frame-0.txt")
    set_rule(c, [("template-sha256", ct.file_sha(f0))], merged=False)
    early = template_cmd(c, f0, "--null-route")
    commit(c.repo, RULE_PATH, read(c.rule))
    return each(stops(early, "not template-sha256"), template_cmd(c, f0, "--null-route")[0] == 0)


@case("template: after null: stopped the null route is open, but not after a pass")
def _():
    c, c2 = at("caught"), frame1(range(4))
    for x in (c, c2):
        assert null(cli(x, "stopped", "--cause", "invented"), "stopped")
    return each(null_route(c)[0] == 0, refused(null_route(c2), "no null route"))


@case("rounds and template: a judge run left out of the ledger stops them before an earlier verdict is read")
def _():
    c, c2 = frame1(range(8)), frame1(range(3))
    pin_template(c2, c2.w("frame-1.txt"))
    good = [rounds(fork(c), 2), template_cmd(fork(c2), c2.w("frame-1.txt"))]
    for x in (c, c2):
        transcript(x, prompts(x, 1)[0], GOOD_PICK)
    words = "not in the ledger exactly once"
    return each(good[0][0] == good[1][0] == 0, stops(rounds(c, 2), words),
                stops(template_cmd(c2, c2.w("frame-1.txt")), words), stops(score(c2, 1), words))


@case("stopped: it ends the test: every command but the null route, stopped and labels is refused and writes nothing")
def _():
    c, c2 = at("rounds0"), at("listed")
    for x in (c, c2):
        assert null(cli(x, "stopped", "--cause", "invented"), "stopped")
    pin_template(c, c.w("frame-0.txt"))
    before = [files(x) for x in (c, c2)]
    route = template_cmd(fork(c), c.w("frame-0.txt"), "--null-route")
    res = [rounds(c, 0), judge(c, 0, 0, 2), score(c, 0), strike(c2, 1), cli(c2, "frames", "lists"), finish(c2),
           checker(c2, "checker-request-1.txt", checker_answer(range(4))), writer(c2, "writer-request.txt", js(FRAMES)),
           dry_score(c), cli(c, "dry-prompts"), dry_run(c, "judge"), topics_cmd(c), pool_cmd(c)]
    return each(*(refused(r, "the test has ended as null: stopped (stopped.txt)") for r in res),
                [files(x) for x in (c, c2)] == before, cli(c, "labels")[0] == 0,
                route[0] == 0, null(cli(c, "stopped", "--cause", "another cause"), "stopped"))


@case("stopped: refused once a longer frame was scored as passing, not after one that failed or a caught frame 0")
def _():
    out = []
    for hits, end in ((range(4), False), (range(8), True)):
        c = frame1(hits)
        ok(score(c, 1))
        res = cli(c, "stopped", "--cause", "invented")
        out += [null(res, "stopped") if end else refused(res, "scored as passing"),
                os.path.exists(c.w("stopped.txt")) == end]
    return each(*out)


@case("stopped: prints and writes the null with its cause and H of each frame scored, before any score too")
def _():
    c, c2 = at("caught"), at("pool")
    res, res2 = (cli(x, "stopped", "--cause", "an invented cause") for x in (c, c2))
    text = "null: stopped\ncause: an invented cause\n"
    return each(null(res, "stopped"), null(res2, "stopped"), "cause: an invented cause\n" in res[1],
                read(c.w("stopped.txt")) == text + "frame 0: H 9 (run 1, as score printed it)\n",
                read(c2.w("stopped.txt")) == text)


# ----------------------------------------------------------------------------- run
bad = 0
for name, fn in CASES:
    try:
        good = bool(fn())
    except Exception as exc:  # an exception in the code under test counts as a failed case
        good = False
        name += f"  [{type(exc).__name__}: {exc}]"
    bad += not good
    print("PASS" if good else "FAIL", "-", name, flush=True)
print(f"{len(CASES) - bad} of {len(CASES)} pass")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if bad else 0)
