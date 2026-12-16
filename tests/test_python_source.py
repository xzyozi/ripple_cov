"""C-002 Pythonソースアダプタのテスト（TR-003、TR-004、TR-005）。"""

from __future__ import annotations

from pathlib import Path

from ripple_cov.adapters.python_source import PythonAnalysis, analyze
from ripple_cov.ir import Confidence, SymbolKind


def _write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


def _edges(result: PythonAnalysis) -> set[tuple[str, str, str]]:
    return {(edge.src_id, edge.dst_id, edge.confidence.value) for edge in result.edges}


def test_symbols_ranges_kinds_and_decorators(tmp_path: Path) -> None:
    source = (
        "def top():\n"  # 1
        "    pass\n"  # 2
        "\n"  # 3
        "\n"  # 4
        "class Cls:\n"  # 5
        "    @staticmethod\n"  # 6
        "    def method(x):\n"  # 7
        "        def inner():\n"  # 8
        "            return 1\n"  # 9
        "        return inner()\n"  # 10
        "\n"  # 11
        "    async def am(self):\n"  # 12
        "        pass\n"  # 13
    )
    _write(tmp_path, {"m.py": source})
    result = analyze(tmp_path)
    found = {s.id: (s.name, s.kind, s.start_line, s.end_line) for s in result.symbols}
    assert found == {
        "m.py::top": ("top", SymbolKind.FUNCTION, 1, 2),
        "m.py::Cls.method": ("Cls.method", SymbolKind.METHOD, 6, 10),
        "m.py::Cls.method.inner": ("Cls.method.inner", SymbolKind.FUNCTION, 8, 9),
        "m.py::Cls.am": ("Cls.am", SymbolKind.METHOD, 12, 13),
    }


def test_duplicate_definitions_get_start_line_suffix(tmp_path: Path) -> None:
    _write(tmp_path, {"m.py": "def f():\n    pass\n\n\ndef f():\n    pass\n"})
    ids = [s.id for s in analyze(tmp_path).symbols]
    assert ids == ["m.py::f", "m.py::f@5"]


def test_direct_and_heuristic_edges(tmp_path: Path) -> None:
    a = (
        "import os\n"
        "import b\n"
        "from b import helper\n"
        "from b import Klass as K\n"
        "\n"
        "def run():\n"
        "    helper()\n"
        "    b.other()\n"
        "    K()\n"
        "    k = K()\n"
        "    k.work()\n"
        "    len([])\n"
        "    os.getcwd()\n"
        "    unknown_name()\n"
    )
    b = (
        "def helper():\n"
        "    return 1\n"
        "\n"
        "def other():\n"
        "    return 2\n"
        "\n"
        "class Klass:\n"
        "    def __init__(self):\n"
        "        self.setup()\n"
        "\n"
        "    def setup(self):\n"
        "        pass\n"
        "\n"
        "    def work(self):\n"
        "        return helper()\n"
    )
    _write(tmp_path, {"a.py": a, "b.py": b})
    assert _edges(analyze(tmp_path)) == {
        ("a.py::run", "b.py::helper", "direct"),
        ("a.py::run", "b.py::other", "direct"),
        ("a.py::run", "b.py::Klass.__init__", "direct"),
        ("a.py::run", "b.py::Klass.work", "heuristic"),
        ("b.py::Klass.__init__", "b.py::Klass.setup", "direct"),
        ("b.py::Klass.work", "b.py::helper", "direct"),
    }


def test_nested_function_call_is_direct(tmp_path: Path) -> None:
    _write(tmp_path, {"m.py": "def outer():\n    def inner():\n        return 1\n    return inner()\n"})
    assert _edges(analyze(tmp_path)) == {("m.py::outer", "m.py::outer.inner", "direct")}


def test_direct_supersedes_heuristic_for_same_pair(tmp_path: Path) -> None:
    source = (
        "class A:\n"
        "    def f(self):\n"
        "        self.g()\n"
        "        other.g()\n"
        "\n"
        "    def g(self):\n"
        "        pass\n"
    )
    _write(tmp_path, {"m.py": source})
    assert _edges(analyze(tmp_path)) == {("m.py::A.f", "m.py::A.g", "direct")}


def test_super_init_does_not_create_heuristic_edges(tmp_path: Path) -> None:
    source = (
        "class A:\n"
        "    def __init__(self):\n"
        "        pass\n"
        "\n"
        "class B(A):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
    )
    _write(tmp_path, {"m.py": source})
    assert analyze(tmp_path).edges == []


def test_relative_import_and_src_layout(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "from .b import f\n\ndef g():\n    f()\n",
            "pkg/b.py": "def f():\n    pass\n",
            "src/lib/__init__.py": "",
            "src/lib/util.py": "def u():\n    pass\n",
            "app.py": "import lib.util\n\ndef go():\n    lib.util.u()\n",
        },
    )
    assert _edges(analyze(tmp_path)) == {
        ("pkg/a.py::g", "pkg/b.py::f", "direct"),
        ("app.py::go", "src/lib/util.py::u", "direct"),
    }


def test_calls_outside_functions_and_decorators_have_no_source(tmp_path: Path) -> None:
    source = "def deco(f):\n    return f\n\n@deco\ndef target():\n    pass\n\ntarget()\n"
    _write(tmp_path, {"m.py": source})
    assert analyze(tmp_path).edges == []


def test_syntax_error_file_is_skipped_and_others_continue(tmp_path: Path) -> None:
    _write(tmp_path, {"bad.py": "def broken(:\n", "good.py": "def ok():\n    pass\n"})
    result = analyze(tmp_path)
    assert [s.id for s in result.symbols] == ["good.py::ok"]
    assert [(item.path, item.code) for item in result.skipped] == [("bad.py", "E-005")]


def test_excluded_directories_are_not_scanned(tmp_path: Path) -> None:
    _write(tmp_path, {"venv/x.py": "def v():\n    pass\n", "build/y.py": "def b():\n    pass\n", "ok.py": "def k():\n    pass\n"})
    assert [s.id for s in analyze(tmp_path).symbols] == ["ok.py::k"]


def test_confidence_values_are_enum_members(tmp_path: Path) -> None:
    _write(tmp_path, {"m.py": "class A:\n    def f(self):\n        x.g()\n\n    def g(self):\n        pass\n"})
    (edge,) = analyze(tmp_path).edges
    assert edge.confidence is Confidence.HEURISTIC
