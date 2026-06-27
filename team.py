"""
ai-team v5: PocketFlow-style pipeline + Critic retry routing + Agent Cards
+ LLM proxy trace logging + SAFE self-improve from execution traces
Pipeline: Planner -> Coder -> Tester -> Critic -> (loop) -> Final
self-improve: reads its own code, proposes an improved copy in a NEW file, tests it,
NEVER overwrites the working file. Human approves the swap.
"""
import os, json, time, re, subprocess, sys, tempfile, urllib.request, urllib.error
from flow import Node, Flow
from cards import CARDS, validate_inputs

PROVIDERS = {
    "groq":       {"base":"https://api.groq.com/openai/v1","key_env":"GROQ_API_KEY","key_file":".groq_key"},
    "openai":     {"base":"https://api.openai.com/v1","key_env":"OPENAI_API_KEY","key_file":".openai_key"},
    "openrouter": {"base":"https://openrouter.ai/api/v1","key_env":"OPENROUTER_API_KEY","key_file":".openrouter_key"},
    "local":      {"base":"http://localhost:11434/v1","key_env":"LOCAL_API_KEY","key_file":None},
}
HERE = os.path.dirname(os.path.abspath(__file__))
TRACE_PATH = os.path.join(HERE, "traces.jsonl")

def _load_key(p):
    if p["key_env"] and os.environ.get(p["key_env"]): return os.environ[p["key_env"]]
    if p["key_file"]:
        fp = os.path.join(HERE, p["key_file"])
        if os.path.exists(fp): return open(fp).read().strip()
    return ""

class ModelRouter:
    def __init__(self, default_provider="groq", default_model="llama-3.3-70b-versatile"):
        self.dp, self.dm = default_provider, default_model
    def chat(self, system, user, provider=None, model=None, temperature=0.3, agent=None):
        t0 = time.time()
        out = self._chat_raw(system, user, provider, model, temperature)
        try:
            rec = {"t": round(t0, 3), "agent": agent, "provider": provider or self.dp,
                   "model": model or self.dm, "system": system[:120],
                   "user_len": len(user), "out_len": len(out) if isinstance(out, str) else 0,
                   "latency": round(time.time() - t0, 2),
                   "error": isinstance(out, str) and out.startswith("[")}
            with open(TRACE_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        return out
    def _chat_raw(self, system, user, provider=None, model=None, temperature=0.3):
        provider = provider or self.dp; model = model or self.dm
        p = PROVIDERS.get(provider, PROVIDERS["groq"]); key = _load_key(p)
        if not key and provider != "local": return f"[NO KEY for {provider}]"
        body = json.dumps({"model":model,"temperature":temperature,
            "messages":[{"role":"system","content":system},{"role":"user","content":user}]}).encode()
        req = urllib.request.Request(p["base"]+"/chat/completions", data=body,
            headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","User-Agent":"ai-team/4.0"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            return f"[HTTP {e.code} from {provider}] {e.read().decode()[:200]}"

def extract_code(text):
    fence = chr(96) * 3
    m = re.findall(fence + r"(?:python)?\s*(.*?)" + fence, text, re.S)
    return (m[-1].strip() if m else text.strip())

class Memory:
    def __init__(self):
        self.path = os.path.join(HERE,"memory.json")
        self.items = json.load(open(self.path,encoding="utf-8")) if os.path.exists(self.path) else []
    def add(self, role, content):
        self.items.append({"role":role,"content":content[:2000],"t":time.time()})
        json.dump(self.items, open(self.path,"w",encoding="utf-8"), ensure_ascii=False, indent=2)
    def context(self, n=8):
        return "\n".join(f"[{i['role']}] {i['content'][:400]}" for i in self.items[-n:])

class Agent:
    def __init__(self, name, role, router, provider=None, model=None):
        self.name, self.role, self.router, self.provider, self.model = name, role, router, provider, model
        self.card = CARDS.get(name, {})
    def act(self, task, memory, extra=""):
        user = f"SHARED MEMORY:\n{memory.context()}\n\nTASK:\n{task}\n{extra}\n\nDo YOUR part only, concisely."
        out = self.router.chat(self.role, user, self.provider, self.model, agent=self.name)
        memory.add(self.name, out); return out

def smart_test(code, timeout=15):
    rep = {"interactive":False,"ok":False,"returncode":None,"stdout":"","stderr":"","summary":""}
    if re.search(r"\binput\s*\(", code): rep["interactive"]=True
    f = tempfile.NamedTemporaryFile("w",suffix=".py",delete=False,encoding="utf-8"); f.write(code); f.close()
    try:
        p = subprocess.run([sys.executable,f.name],capture_output=True,text=True,timeout=timeout,input="")
        rep["returncode"],rep["stdout"],rep["stderr"]=p.returncode,p.stdout,p.stderr
        rep["ok"]=(p.returncode==0)
        if rep["ok"]: rep["summary"]="PASS"+(" (interactive: empty stdin)" if rep["interactive"] else "")
        else:
            tb=(p.stderr or "").strip().splitlines(); rep["summary"]="FAIL: "+(tb[-1] if tb else "non-zero exit")
    except subprocess.TimeoutExpired:
        rep["summary"]="FAIL: TIMEOUT (waiting for input or infinite loop)"
    finally: os.unlink(f.name)
    return rep

class _CoderNode(Node):
    def __init__(self, c): self.c = c
    def prep(self, s): return s["task"], s.get("feedback", "")
    def exec(self, p): return extract_code(self.c.coder.act(p[0], self.c.m, extra=p[1]))
    def post(self, s, p, r):
        s["code"] = r
        print(f"--- Round {s['round'] + 1} ---\nCODE:\n{r}\n")
        return "test"

class _TesterNode(Node):
    def __init__(self, c): self.c = c
    def prep(self, s): return s["code"]
    def exec(self, p): return smart_test(p)
    def post(self, s, p, r):
        s["test"] = r
        print("TESTER:", r["summary"])
        if r["stdout"].strip(): print("  stdout:", r["stdout"].strip()[:200])
        self.c.m.add("Tester", r["summary"])
        return "review"

class _CriticNode(Node):
    def __init__(self, c): self.c = c
    def prep(self, s): return s["task"], s["code"], s["test"]
    def exec(self, p):
        return self.c.critic.act(p[0], self.c.m, extra=f"CODE:\n{p[1]}\nTEST: {p[2]['summary']}")
    def post(self, s, p, r):
        s["round"] += 1
        print("CRITIC:\n", r, "\n")
        if "APPROVED" in r.upper() and s["test"]["ok"]:
            print(">>> Approved AND tests passed.")
            return "done"
        if s["round"] >= s["max_rounds"]:
            print(">>> Max rounds reached - stopping with best effort.")
            return "giveup"
        fb = f"Critic:\n{r}\nTest:{json.dumps({'ok': s['test']['ok'], 'summary': s['test']['summary'], 'stderr': s['test']['stderr'][:300]})}"
        s["feedback"] = "Fix using feedback:\n" + fb
        return "retry"

def _trace_digest():
    if not os.path.exists(TRACE_PATH): return "(no traces yet)"
    from collections import defaultdict
    agg = defaultdict(lambda: {"n": 0, "err": 0, "lat": 0.0})
    for line in open(TRACE_PATH, encoding="utf-8"):
        try: rr = json.loads(line)
        except Exception: continue
        a = agg[rr.get("agent") or rr.get("model")]
        a["n"] += 1; a["err"] += int(bool(rr.get("error"))); a["lat"] += rr.get("latency", 0)
    if not agg: return "(no traces yet)"
    return "\n".join(f"{k}: calls={v['n']} errors={v['err']} avg_lat={v['lat'] / max(v['n'], 1):.1f}s"
                     for k, v in agg.items())

class Coordinator:
    def __init__(self, router=None):
        self.m = Memory(); r = router or ModelRouter()
        FAST = "llama-3.1-8b-instant"
        STRONG = "llama-3.3-70b-versatile"
        self.planner=Agent("Planner","Planner. Break task into 3-5 steps. No code.",r, provider="groq", model=FAST)
        self.coder  =Agent("Coder","Senior engineer. Output ONLY one python code block. Avoid input(); self-verify with asserts.",r, provider="groq", model=STRONG)
        self.critic =Agent("Critic","Strict reviewer. Bullet bugs. If tests already PASS, do NOT demand cosmetic changes. LAST line exactly: VERDICT: APPROVED or VERDICT: REVISE",r, provider="groq", model=STRONG)
        self.final  =Agent("Final","Summarize in 3-4 lines: what was built, tests, how to run.",r, provider="groq", model=FAST)
    def run(self, task, max_rounds=3):
        print(f"\n=== TASK: {task} ===")
        print(f"[Models] Planner/Final={self.planner.model}  Coder/Critic={self.coder.model}\n")
        print("PLANNER:\n", self.planner.act(task, self.m), "\n")
        shared = {"task": task, "max_rounds": max_rounds, "round": 0, "feedback": ""}
        coder, tester, critic = _CoderNode(self), _TesterNode(self), _CriticNode(self)
        f = Flow(coder)
        f.edge(coder, "test", tester)
        f.edge(tester, "review", critic)
        f.edge(critic, "retry", coder)   # Critic retry routing
        outcome = f.run(shared)           # terminal action: "done" / "giveup"
        print(f"[Flow] outcome={outcome} after {shared['round']} round(s)")
        print("FINAL:\n", self.final.act(task, self.m), "\n")
        print("=== DONE ===")
        return shared.get("code", "")

def self_improve():
    """Read own source, ask team to improve it, write to a NEW file, test it. Never overwrites."""
    src_path = os.path.abspath(__file__)
    src = open(src_path, encoding="utf-8").read()
    print("=== SELF-IMPROVE (safe mode) ===")
    print(f"Reading own code: {src_path} ({len(src)} chars)")
    r = ModelRouter(); m = Memory()
    coder = Agent("Coder","You improve Python code. Output ONLY one full python code block: the COMPLETE improved file. Keep it runnable, keep the same CLI behavior, do not remove features.",r)
    digest = _trace_digest()
    print("=== TRACE DIGEST (real execution stats) ===\n" + digest + "\n")
    improved = extract_code(coder.act(
        "Improve this multi-agent platform's own source code. PRIORITIZE fixing the agents/models with the highest errors or latency shown in TRACE STATS (readability, robustness, small features). Output the FULL file.",
        m, extra="TRACE STATS:\n" + digest + "\n\nCURRENT SOURCE:\n" + src))
    out_path = os.path.join(HERE, f"team_improved_{int(time.time())}.py")
    open(out_path,"w",encoding="utf-8").write(improved)
    print(f"Wrote candidate: {out_path} ({len(improved)} chars)")
    # safety test: does the new file at least import / show help without crashing?
    rep = smart_test(improved.replace('if __name__ == "__main__":','if False:'))  # neutralize main, just import-test
    print("SAFETY TEST:", rep["summary"])
    if rep["ok"]:
        print("\n>>> Candidate passes basic safety test.")
        print(">>> WORKING FILE NOT TOUCHED. Review it, then replace manually if you like:")
        print(f"    Copy-Item '{out_path}' '{src_path}' -Force")
    else:
        print("\n>>> Candidate FAILED safety test — discard it. Working file is safe.")
        print("   stderr:", rep["stderr"][:300])
    return out_path

def chat():
    """Interactive mode: talk to the agent team in a loop. Memory persists across turns."""
    print("=== ai-team (CHAT MODE) ===")
    print("Talk to your AI team. Just type what you want.")
    print("Commands:  exit = quit   |   reset = clear memory   |   /improve = self-improve the platform\n")
    coord = Coordinator()
    router = ModelRouter()
    assistant = Agent("Assistant", "You are a friendly AI assistant. Chat naturally and helpfully. Keep replies short.", router, provider="groq", model="llama-3.1-8b-instant")
    while True:
        try:
            task = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye!"); break
        if not task:
            continue
        if task.lower() in ("exit", "quit"):
            print("bye!"); break
        if task.lower() == "/improve":
            self_improve(); print(); continue
        if task.lower() == "reset":
            try: os.remove(coord.m.path)
            except FileNotFoundError: pass
            coord.m.items = []
            print("[memory cleared]\n"); continue
        # Decide: is this a coding task, or just conversation?
        intent = router.chat(
            "Classify the user message. Reply with ONLY one word: CODE if they want code/a program/a function written or fixed, otherwise CHAT.",
            task, provider="groq", model="llama-3.1-8b-instant").upper()
        if "CODE" in intent:
            coord.run(task)
        else:
            reply = assistant.act(task, coord.m)
            print("team>", reply)
        print()

if __name__ == "__main__":
    # No arguments  => unified interactive chat (just run: python team.py)
    # With a task    => run once (python team.py "your task")
    if len(sys.argv) == 1:
        chat()
    elif sys.argv[1] == "--self-improve":
        self_improve()
    else:
        Coordinator().run(" ".join(sys.argv[1:]))
