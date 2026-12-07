"""Single proposal process. Only the trusted installation supplies tool helpers."""

import json
import os
import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    strict = os.environ.get("TOPORESEARCH_STRICT") == "1"
    init_globals = None
    if strict:
        from toporesearch.policy import (
            ProposalImportGuard,
            install_runtime_policy,
            restricted_builtins,
        )

        sys.meta_path.insert(0, ProposalImportGuard())
        install_runtime_policy()
        init_globals = {"__builtins__": restricted_builtins()}

    request = json.load(sys.stdin)

    # Keep the proposal channel separate from anything design.py prints: duplicate the
    # real stdout, then point fd 1 at stderr so stray output cannot corrupt the JSON.
    channel = os.dup(1)
    os.dup2(2, 1)
    result = runpy.run_path("design.py", init_globals=init_globals)["propose_design"](
        request
    )
    payload = json.dumps(result, allow_nan=False).encode()
    while payload:
        payload = payload[os.write(channel, payload):]
    os.close(channel)
