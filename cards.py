CARDS = {
    "Planner": {"inputs": ["task"], "outputs": ["plan"], "model_tier": "fast", "capabilities": ["decompose"], "no_code": True},
    "Coder": {"inputs": ["task", "feedback"], "outputs": ["code"], "model_tier": "strong", "capabilities": ["write_python", "self_verify"]},
    "Tester": {"inputs": ["code"], "outputs": ["report"], "tool": "smart_test"},
    "Critic": {"inputs": ["code", "test"], "outputs": ["verdict"], "model_tier": "strong", "capabilities": ["review"], "verdict_values": ["APPROVED", "REVISE"]},
    "Final": {"inputs": ["task"], "outputs": ["summary"], "model_tier": "fast"},
}
def get_card(name): return CARDS.get(name, {})
def validate_inputs(name, shared):
    return [k for k in CARDS.get(name, {}).get("inputs", []) if k not in shared]
