"""Static and runtime policy for proposal sources.

The research protocol tells an agent that every physics query goes through the
controller, that only design.py may change, and that held-out results stay out of the
development workspace. Those rules used to live only in prose. This module turns them
into three layered checks:

* check_design_source parses a design.py and reports what it may not do. It sees the
  source, so it can forbid the full module list.
* restricted_builtins gives the proposal namespace a builtins mapping in which file
  access and dynamic code execution raise, and in which __import__ refuses forbidden
  modules.
* ProposalImportGuard is installed in the proposal worker and refuses module
  resolution a proposal must not perform, so a private solver cannot be reached even
  when the static check is bypassed.

The runtime layers can only refuse what is not already imported: numpy and scipy
preload ctypes, importlib, marshal, pathlib, pickle, shutil, tempfile and urllib, so
those modules are covered by the static check alone. The proposal worker starts cold,
so install_runtime_policy imports ctypes itself before the audit hook exists; see its
docstring for why that has to happen first.
"""
import ast
import builtins

PROTECTED_PACKAGE = "toporesearch"
ALLOWED_PACKAGE_MODULES = frozenset({"toporesearch.strategies"})

FORBIDDEN_MODULES = frozenset({
    "subprocess", "socket", "ssl", "urllib", "http", "requests", "multiprocessing",
    "ctypes", "importlib", "pty", "fcntl", "signal", "shutil", "pickle", "marshal",
    "pathlib", "glob", "tempfile", "webbrowser",
})

PRELOADED_BY_NUMPY = frozenset({
    "ctypes", "importlib", "marshal", "pathlib", "pickle", "shutil", "tempfile",
    "urllib",
})

RUNTIME_BLOCKED_MODULES = FORBIDDEN_MODULES - PRELOADED_BY_NUMPY

DENIED_BUILTINS = ("open", "exec", "eval", "compile", "input", "breakpoint")

FORBIDDEN_BUILTINS = DENIED_BUILTINS + ("__import__",)

FORBIDDEN_ATTR_CALLS = {
    "os": frozenset({
        "system", "popen", "execv", "execve", "execl", "execlp", "execvp", "spawnv",
        "spawnve", "spawnl", "spawnlp", "fork", "forkpty", "kill", "killpg", "remove",
        "unlink", "rmdir", "listdir", "scandir", "walk", "chdir", "environ", "getenv",
        "putenv",
    }),
    "np": frozenset({
        "load", "save", "savez", "savez_compressed", "fromfile", "tofile", "loadtxt",
        "genfromtxt",
    }),
    "numpy": frozenset({
        "load", "save", "savez", "savez_compressed", "fromfile", "tofile", "loadtxt",
        "genfromtxt",
    }),
    "io": frozenset({"open"}),
    "subprocess": frozenset({"run", "Popen", "call", "check_output", "check_call"}),
    "socket": frozenset({"socket", "create_connection"}),
    "shutil": frozenset({"copy", "copytree", "rmtree", "move"}),
    "glob": frozenset({"glob", "iglob"}),
}

REQUIRED_FUNCTION = "propose_design"


def _root(name):
    return name.split(".")[0]


def _module_violations(name, allowed_package_modules):
    if not name:
        return []
    if _root(name) in FORBIDDEN_MODULES:
        return ["imports forbidden module %s" % name]
    if name.startswith(PROTECTED_PACKAGE + ".") and name not in allowed_package_modules:
        return ["imports protected module %s" % name]
    return []


def check_design_source(source, *, allow_strategies_helper=False):
    """Return the sorted policy violations found in a design.py source string."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return ["syntax error: %s" % exc]

    allowed_package_modules = (
        ALLOWED_PACKAGE_MODULES if allow_strategies_helper else frozenset()
    )
    violations = []
    if not any(
        isinstance(node, ast.FunctionDef) and node.name == REQUIRED_FUNCTION
        for node in tree.body
    ):
        violations.append(
            "design.py must define a top-level %s(request)" % REQUIRED_FUNCTION
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == PROTECTED_PACKAGE:
                    violations.append("imports protected package %s" % alias.name)
                    continue
                violations.extend(_module_violations(alias.name, allowed_package_modules))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            module = node.module or ""
            module_violations = _module_violations(module, allowed_package_modules)
            violations.extend(module_violations)
            if not module_violations and module == PROTECTED_PACKAGE:
                for alias in node.names:
                    full = "%s.%s" % (module, alias.name)
                    if full not in allowed_package_modules:
                        violations.append("imports protected name %s" % full)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_BUILTINS:
                violations.append("calls forbidden builtin %s()" % func.id)
            elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                forbidden = FORBIDDEN_ATTR_CALLS.get(func.value.id)
                if forbidden and func.attr in forbidden:
                    violations.append("calls %s.%s()" % (func.value.id, func.attr))
    return sorted(set(violations))


def blocked_module(fullname, *, allow_strategies_helper=False):
    """Return True when a proposal may not import this module."""
    if _root(fullname) in RUNTIME_BLOCKED_MODULES:
        return True
    if fullname == PROTECTED_PACKAGE:
        return not allow_strategies_helper
    if fullname.startswith(PROTECTED_PACKAGE + "."):
        allowed = ALLOWED_PACKAGE_MODULES if allow_strategies_helper else frozenset()
        return fullname not in allowed
    return False


class ProposalImportGuard:
    """Meta-path finder that refuses imports a proposal must not make."""

    def __init__(self, *, allow_strategies_helper=False):
        self.allow_strategies_helper = allow_strategies_helper

    def find_spec(self, fullname, path=None, target=None):
        if blocked_module(fullname, allow_strategies_helper=self.allow_strategies_helper):
            raise ImportError("proposal policy: import of %s is not allowed" % fullname)
        return None


BLOCKED_EVENTS = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.fork", "os.posix_spawn",
    "socket.connect", "socket.getaddrinfo", "socket.bind", "socket.sendmsg",
    "urllib.Request", "ftplib.connect", "smtplib.connect", "telnetlib.open",
    "webbrowser.open", "ctypes.dlopen", "syslog.open",
})

DEVICE_PATHS = ("/dev/null", "/dev/urandom")


def _allowed_prefixes():
    """Paths a proposal process may open.

    The interpreter's own libraries, the installed package (needed to import the allowed
    helper module) and the ephemeral proposal workspace are permitted. The repository
    root is deliberately excluded so that archived results and held-out artifacts stay
    unreadable from inside a proposal.
    """
    import os
    import sys

    package_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.dirname(package_dir)
    prefixes = {
        os.path.abspath(sys.prefix),
        os.path.abspath(sys.base_prefix),
        os.path.abspath(os.getcwd()),
        package_dir,
    }
    for path in sys.path:
        if not path:
            continue
        resolved = os.path.abspath(path)
        if resolved != repo_root:
            prefixes.add(resolved)
    return tuple(sorted(prefixes))


def install_runtime_policy(*, allow_strategies_helper=False):
    """Install audit hooks that a proposal cannot remove.

    Covers what the import guard cannot: file access outside the interpreter's own
    library paths and the proposal workspace, process creation, network use and dynamic
    library loading.

    ctypes is imported before the hook exists because it dlopens the interpreter handle
    while it initialises. Refusing that one dlopen makes numpy and scipy unimportable
    on CPython builds whose ctypes does not tolerate a refused load, which would break
    every legitimate proposal. Loading the handle first keeps the allowed stack
    importable and still refuses every dlopen a proposal attempts afterwards,
    ctypes.CDLL(None) included.
    """
    import os
    import sys

    try:
        import ctypes  # noqa: F401 - preloaded so the allowed stack can import it
    except ImportError:
        pass

    prefixes = _allowed_prefixes()

    def hook(event, args):
        if event == "open":
            target = args[0]
            if isinstance(target, int):
                return
            try:
                path = os.path.abspath(os.fspath(target))
            except TypeError:
                return
            if path.startswith(DEVICE_PATHS) or path.startswith(prefixes):
                return
            raise PermissionError(
                "proposal policy: opening %s is not allowed" % path
            )
        if event in BLOCKED_EVENTS:
            raise PermissionError("proposal policy: %s is not allowed" % event)
        if event == "import" and args and isinstance(args[0], str):
            if blocked_module(args[0], allow_strategies_helper=allow_strategies_helper):
                raise ImportError(
                    "proposal policy: import of %s is not allowed" % args[0]
                )

    sys.addaudithook(hook)


def restricted_builtins(*, allow_strategies_helper=False):
    """Return a builtins mapping for the proposal namespace.

    File access and dynamic execution raise, and __import__ refuses the modules a
    proposal may not reach. Libraries imported by the proposal keep the real builtins.
    """
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if blocked_module(name, allow_strategies_helper=allow_strategies_helper):
            raise ImportError("proposal policy: import of %s is not allowed" % name)
        return real_import(name, globals, locals, fromlist, level)

    def denied(name):
        def stub(*args, **kwargs):
            raise PermissionError("proposal policy: %s() is not allowed" % name)

        return stub

    restricted = dict(vars(builtins))
    restricted["__import__"] = guarded_import
    for name in DENIED_BUILTINS:
        restricted[name] = denied(name)
    return restricted
