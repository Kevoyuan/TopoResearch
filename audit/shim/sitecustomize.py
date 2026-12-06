"""Isolate a replicate worktree from the editable install in the shared venv.

Set TOPORESEARCH_ISOLATE=<worktree> and put this directory on PYTHONPATH.
Removes the editable-install meta-path finder so `import toporesearch`
resolves to the worktree copy instead of the main checkout.
"""
import os
import sys

target = os.environ.get("TOPORESEARCH_ISOLATE")
if target:
    sys.meta_path[:] = [
        f for f in sys.meta_path
        if not getattr(f, "__module__", "").startswith("__editable__")
        and "editable" not in repr(type(f)).lower()
    ]
    if target not in sys.path:
        sys.path.insert(0, target)
