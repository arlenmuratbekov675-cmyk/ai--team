class Node:
    def prep(self, shared): return None
    def exec(self, prep): return None
    def post(self, shared, prep, res): return "default"
    def run(self, shared, retries=1):
        p = self.prep(shared); r = None
        for attempt in range(retries):
            try: r = self.exec(p); break
            except Exception as e:
                r = {"error": str(e)}
                if attempt == retries - 1: break
        return self.post(shared, p, r)

class Flow:
    def __init__(self, start): self.start = start; self.edges = {}
    def edge(self, node, action, nxt): self.edges[(id(node), action)] = nxt; return self
    def run(self, shared, max_steps=12):
        node = self.start
        for _ in range(max_steps):
            action = node.run(shared)
            nxt = self.edges.get((id(node), action))
            if nxt is None: return action
            node = nxt
        return "max_steps_exceeded"
