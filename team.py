"""
ai-team v4: modular multi-agent platform with SAFE self-improve
Pipeline: Planner -> Coder -> Tester -> Critic -> (loop) -> Final
self-improve: reads its own code, proposes an improved copy in a NEW file, tests it,
NEVER overwrites the working file. Human approves the swap.
"""
import os
import json
import time
import re
import subprocess
import sys
import tempfile
import urllib.request
import urllib.error

# Define providers and their API keys
PROVIDERS = {
    "groq":       {"base":"https://api.groq.com/openai/v1","key_env":"GROQ_API_KEY","key_file":".groq_key"},
    "openai":     {"base":"https://api.openai.com/v1","key_env":"OPENAI_API_KEY","key_file":".openai_key"},
    "openrouter": {"base":"https://openrouter.ai/api/v1","key_env":"OPENROUTER_API_KEY","key_file":".openrouter_key"},
    "local":      {"base":"http://localhost:11434/v1","key_env":"LOCAL_API_KEY","key_file":None},
}

# Get the current directory
HERE = os.path.dirname(os.path.abspath(__file__))

def _load_key(p):
    """
    Load API key from environment variable or file.
    
    Args:
        p (dict): Provider dictionary with key_env and key_file.
    
    Returns:
        str: API key.
    """
    if p["key_env"] and os.environ.get(p["key_env"]): 
        return os.environ[p["key_env"]]
    if p["key_file"]:
        fp = os.path.join(HERE, p["key_file"])
        if os.path.exists(fp): 
            return open(fp).read().strip()
    return ""

class ModelRouter:
    """
    Model router class to handle API requests.
    
    Attributes:
        dp (str): Default provider.
        dm (str): Default model.
    """
    def __init__(self, default_provider="groq", default_model="llama-3.3-70b-versatile"):
        self.dp, self.dm = default_provider, default_model

    def chat(self, system, user, provider=None, model=None, temperature=0.3):
        """
        Send a chat request to the API.
        
        Args:
            system (str): System message.
            user (str): User message.
            provider (str, optional): Provider to use. Defaults to None.
            model (str, optional): Model to use. Defaults to None.
            temperature (float, optional): Temperature for the model. Defaults to 0.3.
        
        Returns:
            str: Response from the API.
        """
        provider = provider or self.dp; model = model or self.dm
        p = PROVIDERS.get(provider, PROVIDERS["groq"]); key = _load_key(p)
        if not key and provider != "local": 
            return f"[NO KEY for {provider}]"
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
    """
    Extract code from a given text.
    
    Args:
        text (str): Text to extract code from.
    
    Returns:
        str: Extracted code.
    """
    m = re.findall(r"\u0060\u0060\u0060(?:python)?\s*(.*?)\u0060\u0060\u0060", text, re.S)
    return (m[-1].strip() if m else text.strip())

class Memory:
    """
    Memory class to store and retrieve messages.
    
    Attributes:
        path (str): Path to the memory file.
        items (list): List of messages.
    """
    def __init__(self):
        self.path = os.path.join(HERE,"memory.json")
        self.items = json.load(open(self.path,encoding="utf-8")) if os.path.exists(self.path) else []

    def add(self, role, content):
        """
        Add a message to the memory.
        
        Args:
            role (str): Role of the message.
            content (str): Content of the message.
        """
        self.items.append({"role":role,"content":content[:2000],"t":time.time()})
        json.dump(self.items, open(self.path,"w",encoding="utf-8"), ensure_ascii=False, indent=2)

    def context(self, n=8):
        """
        Get the context of the last n messages.
        
        Args:
            n (int, optional): Number of messages to get. Defaults to 8.
        
        Returns:
            str: Context of the last n messages.
        """
        return "\n".join(f"[{i['role']}] {i['content'][:400]}" for i in self.items[-n:])

class Agent:
    """
    Agent class to handle actions.
    
    Attributes:
        name (str): Name of the agent.
        role (str): Role of the agent.
        router (ModelRouter): Model router to use.
        provider (str): Provider to use.
        model (str): Model to use.
    """
    def __init__(self, name, role, router, provider=None, model=None):
        self.name, self.role, self.router, self.provider, self.model = name, role, router, provider, model

    def act(self, task, memory, extra=""):
        """
        Perform an action.
        
        Args:
            task (str): Task to perform.
            memory (Memory): Memory to use.
            extra (str, optional): Extra information. Defaults to "".
        
        Returns:
            str: Response from the action.
        """
        user = f"SHARED MEMORY:\n{memory.context()}\n\nTASK:\n{task}\n{extra}\n\nDo YOUR part only, concisely."
        out = self.router.chat(self.role, user, self.provider, self.model)
        memory.add(self.name, out); return out

def smart_test(code, timeout=15):
    """
    Test a given code.
    
    Args:
        code (str): Code to test.
        timeout (int, optional): Timeout for the test. Defaults to 15.
    
    Returns:
        dict: Test results.
    """
    rep = {"interactive":False,"ok":False,"returncode":None,"stdout":"","stderr":"","summary":""}
    if re.search(r"\binput\s*\(", code): 
        rep["interactive"]=True
    f = tempfile.NamedTemporaryFile("w",suffix=".py",delete=False,encoding="utf-8"); f.write(code); f.close()
    try:
        p = subprocess.run([sys.executable,f.name],capture_output=True,text=True,timeout=timeout,input="")
        rep["returncode"],rep["stdout"],rep["stderr"]=p.returncode,p.stdout,p.stderr
        rep["ok"]=(p.returncode==0)
        if rep["ok"]: 
            rep["summary"]="PASS"+(" (interactive: empty stdin)" if rep["interactive"] else "")
        else:
            tb=(p.stderr or "").strip().splitlines(); rep["summary"]="FAIL: "+(tb[-1] if tb else "non-zero exit")
    except subprocess.TimeoutExpired:
        rep["summary"]="FAIL: TIMEOUT (waiting for input or infinite loop)"
    finally: 
        os.unlink(f.name)
    return rep

class Coordinator:
    """
    Coordinator class to handle the workflow.
    
    Attributes:
        m (Memory): Memory to use.
        planner (Agent): Planner agent.
        coder (Agent): Coder agent.
        critic (Agent): Critic agent.
        final (Agent): Final agent.
    """
    def __init__(self, router=None):
        self.m = Memory(); 
        r = router or ModelRouter()
        self.planner=Agent("Planner","Planner. Break task into 3-5 steps. No code.",r)
        self.coder  =Agent("Coder","Senior engineer. Output ONLY one python code block. Avoid input(); self-verify with asserts.",r)
        self.critic =Agent("Critic","Strict reviewer. Bullet bugs. If tests already PASS, do NOT demand cosmetic changes. LAST line exactly: VERDICT: APPROVED or VERDICT: REVISE",r)
        self.final  =Agent("Final","Summarize in 3-4 lines: what was built, tests, how to run.",r)

    def run(self, task, max_rounds=3):
        """
        Run the workflow.
        
        Args:
            task (str): Task to run.
            max_rounds (int, optional): Maximum number of rounds. Defaults to 3.
        
        Returns:
            str: Final code.
        """
        print(f"\n=== TASK: {task} ===\n")
        print("PLANNER:\n",self.planner.act(task,self.m),"\n")
        code = extract_code(self.coder.act(task,self.m))
        for i in range(max_rounds):
            print(f"--- Round {i+1} ---\nCODE:\n{code}\n")
            rep = smart_test(code); print("TESTER:",rep["summary"])
            if rep["stdout"].strip(): 
                print("  stdout:",rep["stdout"].strip()[:200])
            self.m.add("Tester", rep["summary"])
            review = self.critic.act(task,self.m,extra=f"CODE:\n{code}\nTEST: {rep['summary']}")
            print("CRITIC:\n",review,"\n")
            if "APPROVED" in review.upper() and rep["ok"]:
                print(">>> Approved AND tests passed."); break
            fb=f"Critic:\n{review}\nTest:{json.dumps({'ok':rep['ok'],'summary':rep['summary'],'stderr':rep['stderr'][:300]})}"
            code = extract_code(self.coder.act(task,self.m,extra="Fix using feedback:\n"+fb))
        print("FINAL:\n",self.final.act(task,self.m),"\n")
        print("=== DONE ===")
        return code

def self_improve():
    """
    Self-improve the code.
    
    Returns:
        str: Path to the improved code.
    """
    """Read own source, ask team to improve it, write to a NEW file, test it. Never overwrites."""
    src_path = os.path.abspath(__file__)
    src = open(src_path, encoding="utf-8").read()
    print("=== SELF-IMPROVE (safe mode) ===")
    print(f"Reading own code: {src_path} ({len(src)} chars)")
    r = ModelRouter(); m = Memory()
    coder = Agent("Coder","You improve Python code. Output ONLY one full python code block: the COMPLETE improved file. Keep it runnable, keep the same CLI behavior, do not remove features.",r)
    improved = extract_code(coder.act(
        "Improve this multi-agent platform's own source code (readability, robustness, small features). Output the FULL file.",
        m, extra="CURRENT SOURCE:\n"+src))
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

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--self-improve":
        self_improve()
    else:
        task = " ".join(sys.argv[1:]) or "Write add/sub/mul/div functions with asserts."
        Coordinator().run(task)