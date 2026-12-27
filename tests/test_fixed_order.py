"""S40-T01: `neighbors` and `explain` give the same bytes in every run (DEC-017)."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

SCRIPT = """
import sys
from mdbind.graph_queries import explain_payload, neighbors_payload
from mdbind.index import index_repository
graph = index_repository(sys.argv[1], no_cache=True)
start, end = sys.argv[1] + "/s.md#s", sys.argv[1] + "/e.md#e"
print(neighbors_payload(graph, start, depth=3), explain_payload(graph, start, end))
"""


def test_same_output_with_every_hash_seed(tmp_path):
    # both ways between s and each x: the direction of x depended on the order of a set
    names = [f"x{n}" for n in range(6)]
    links = {"s": names, **{n: ["s", "e", *names] for n in names}, "e": names}
    for name, targets in links.items():
        body = "\n".join(f"[@ref: l]({t}.md#{t})" for t in targets if t != name)
        (tmp_path / f"{name}.md").write_text(f"# {name}\n\n```yaml\nsection: {name}\n```\n\n{body}\n")

    def run(seed):
        environment = {**os.environ, "PYTHONHASHSEED": str(seed)}
        command = [sys.executable, "-c", SCRIPT, str(tmp_path.resolve())]
        return subprocess.run(command, env=environment, capture_output=True, text=True, check=True).stdout

    with ThreadPoolExecutor(4) as pool:
        outputs = set(pool.map(run, range(12)))
    assert len(outputs) == 1 and "x5.md" in outputs.pop()
