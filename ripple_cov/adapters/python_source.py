"""C-002 Pythonソースアダプタ（RIP-DD-001 の F-002）。

標準ライブラリの `ast` で関数・メソッドを SymbolNode に、呼び出しを DependencyEdge にする。
ソースは構文解析するだけで、実行・import しない。

呼び出しの解決規則は RIP-DD-001 の 3.2 を正本とする。解決できない呼び出しは辺を作らない。
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
import os
from pathlib import Path

from ripple_cov.ir import Confidence, DependencyEdge, EdgeType, SymbolKind, SymbolNode

EXCLUDED_DIRS = frozenset({".git", "venv", ".venv", "__pycache__", "build", "dist"})
_MAX_REEXPORT_DEPTH = 5

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class SkippedFile:
    """解析できずにスキップしたファイル。"""

    path: str
    code: str
    reason: str


@dataclass(frozen=True)
class PythonAnalysis:
    symbols: list[SymbolNode]
    edges: list[DependencyEdge]
    skipped: list[SkippedFile]


@dataclass
class _ClassInfo:
    qualname: str
    methods: dict[str, str] = field(default_factory=dict)


@dataclass
class _Imports:
    # 別名 → 取り込んだモジュールの完全な名前（例: np → numpy、m → pkg.mod）
    module_alias: dict[str, str] = field(default_factory=dict)
    # 別名 → （モジュールの名前、その中の名前）。`from m import f as g` の g
    symbol_alias: dict[str, tuple[str, str]] = field(default_factory=dict)
    # リポジトリの外のモジュール・名前に束縛された別名
    external: set[str] = field(default_factory=set)


@dataclass
class _Module:
    file: str
    package_parts: list[str]
    tree: ast.Module
    top_funcs: dict[str, str] = field(default_factory=dict)
    top_classes: dict[str, _ClassInfo] = field(default_factory=dict)
    class_infos: dict[ast.ClassDef, _ClassInfo] = field(default_factory=dict)
    local_defs: dict[str, dict[str, str]] = field(default_factory=dict)
    node_ids: dict[ast.AST, str] = field(default_factory=dict)
    imports: _Imports = field(default_factory=_Imports)


@dataclass
class _Scope:
    kind: str  # "class" または "func"
    name: str
    class_info: _ClassInfo | None = None
    func_id: str | None = None


# ---------------------------------------------------------------------------
# ファイルの収集と構文解析
# ---------------------------------------------------------------------------


def _iter_python_files(repo_root: Path) -> list[str]:
    found: list[str] = []
    for current, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS)
        for name in sorted(files):
            if name.endswith(".py"):
                relative = (Path(current) / name).relative_to(repo_root)
                found.append(relative.as_posix())
    return sorted(found)


def _module_parts(file: str) -> tuple[list[str], list[str]]:
    """ファイルのパスから、（モジュール名の部品、相対 import の基準になるパッケージの部品）を返す。"""
    parts = list(Path(file).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        module = parts[:-1]
        return module, module
    return parts, parts[:-1]


def _module_keys(file: str) -> list[str]:
    """import で参照されうるモジュール名。`src/` 直下の配置にも対応する。"""
    module, _ = _module_parts(file)
    keys: list[str] = []
    if module:
        keys.append(".".join(module))
        if module[0] == "src" and len(module) > 1:
            keys.append(".".join(module[1:]))
    return keys


# ---------------------------------------------------------------------------
# 1回目の走査: シンボルの収集
# ---------------------------------------------------------------------------


class _Collector(ast.NodeVisitor):
    def __init__(self, module: _Module, symbols: list[SymbolNode], seen_ids: set[str]) -> None:
        self.module = module
        self.symbols = symbols
        self.seen_ids = seen_ids
        self.scopes: list[_Scope] = []

    def _qualname(self, name: str) -> str:
        return ".".join([scope.name for scope in self.scopes] + [name])

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        info = _ClassInfo(qualname=self._qualname(node.name))
        self.module.class_infos[node] = info
        if not self.scopes:
            self.module.top_classes.setdefault(node.name, info)
        self.scopes.append(_Scope("class", node.name, class_info=info))
        self.generic_visit(node)
        self.scopes.pop()

    def _visit_function(self, node: FunctionNode) -> None:
        parent = self.scopes[-1] if self.scopes else None
        qualname = self._qualname(node.name)
        start_line = min([node.lineno] + [decorator.lineno for decorator in node.decorator_list])
        end_line = node.end_lineno if node.end_lineno is not None else node.lineno
        symbol_id = f"{self.module.file}::{qualname}"
        if symbol_id in self.seen_ids:
            symbol_id = f"{symbol_id}@{start_line}"
        self.seen_ids.add(symbol_id)
        kind = SymbolKind.METHOD if parent is not None and parent.kind == "class" else SymbolKind.FUNCTION
        self.symbols.append(SymbolNode(symbol_id, self.module.file, qualname, kind, start_line, end_line))
        self.module.node_ids[node] = symbol_id
        if parent is None:
            self.module.top_funcs.setdefault(node.name, symbol_id)
        elif parent.kind == "class" and parent.class_info is not None:
            parent.class_info.methods.setdefault(node.name, symbol_id)
        elif parent.func_id is not None:
            self.module.local_defs.setdefault(parent.func_id, {}).setdefault(node.name, symbol_id)
        self.scopes.append(_Scope("func", node.name, func_id=symbol_id))
        self.generic_visit(node)
        self.scopes.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)


# ---------------------------------------------------------------------------
# import の表
# ---------------------------------------------------------------------------


class _Index:
    """リポジトリ全体のモジュールの索引と、呼び出しの解決に使う表。"""

    def __init__(self, modules: dict[str, _Module], symbols: list[SymbolNode]) -> None:
        keyed: dict[str, list[str]] = {}
        for file in modules:
            for key in _module_keys(file):
                keyed.setdefault(key, []).append(file)
        # 同じ名前に複数のファイルが対応するモジュールは、曖昧なので扱わない
        self.module_files: dict[str, str] = {key: files[0] for key, files in keyed.items() if len(files) == 1}
        self.prefixes: set[str] = set()
        for key in self.module_files:
            parts = key.split(".")
            for index in range(1, len(parts) + 1):
                self.prefixes.add(".".join(parts[:index]))
        self.modules = modules
        self.methods_by_name: dict[str, list[str]] = {}
        for symbol in symbols:
            if symbol.kind is SymbolKind.METHOD:
                short = symbol.name.rsplit(".", 1)[-1]
                self.methods_by_name.setdefault(short, []).append(symbol.id)

    def is_repo_name(self, dotted: str) -> bool:
        return dotted in self.prefixes

    def lookup_top(self, module: str, name: str, depth: int = 0) -> tuple[str | None, _ClassInfo | None]:
        """モジュール直下の関数（id）またはクラスを探す。再エクスポートも辿る。"""
        file = self.module_files.get(module)
        if file is None or depth > _MAX_REEXPORT_DEPTH:
            return None, None
        info = self.modules[file]
        if name in info.top_funcs:
            return info.top_funcs[name], None
        if name in info.top_classes:
            return None, info.top_classes[name]
        alias = info.imports.symbol_alias.get(name)
        if alias is not None:
            return self.lookup_top(alias[0], alias[1], depth + 1)
        return None, None


def _build_imports(module: _Module, index: _Index) -> None:
    imports = module.imports
    for node in ast.walk(module.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    local, target = alias.asname, alias.name
                else:
                    local = target = alias.name.split(".")[0]
                if index.is_repo_name(target):
                    imports.module_alias[local] = target
                else:
                    imports.external.add(local)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from_base(module.package_parts, node)
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                if base is None or not index.is_repo_name(base):
                    imports.external.add(local)
                    continue
                submodule = f"{base}.{alias.name}"
                if index.is_repo_name(submodule):
                    imports.module_alias[local] = submodule
                else:
                    imports.symbol_alias[local] = (base, alias.name)


def _resolve_from_base(package_parts: list[str], node: ast.ImportFrom) -> str | None:
    """`from X import ...` の X を、完全なモジュール名にする（相対 import を含む）。"""
    if node.level == 0:
        return node.module
    keep = len(package_parts) - (node.level - 1)
    if keep < 0:
        return None
    parts = package_parts[:keep]
    if node.module:
        parts = parts + node.module.split(".")
    return ".".join(parts) if parts else None


# ---------------------------------------------------------------------------
# 2回目の走査: 呼び出しの解決
# ---------------------------------------------------------------------------


@dataclass
class _Frame:
    kind: str  # "class" または "func"
    func_id: str | None = None
    class_info: _ClassInfo | None = None
    self_name: str | None = None


def _flatten_attribute(node: ast.expr) -> list[str] | None:
    """`a.b.c` を ["a", "b", "c"] にする。先頭が名前でなければ None。"""
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        parts.reverse()
        return parts
    return None


def _first_arg_name(node: FunctionNode) -> str | None:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Name) and decorator.id == "staticmethod":
            return None
    positional = node.args.posonlyargs + node.args.args
    return positional[0].arg if positional else None


def _is_dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")


class _CallVisitor(ast.NodeVisitor):
    def __init__(self, module: _Module, index: _Index) -> None:
        self.module = module
        self.index = index
        self.frames: list[_Frame] = []
        self.edges: dict[tuple[str, str], Confidence] = {}

    # --- 辺の登録 ---------------------------------------------------------

    def _add(self, src: str, dst: str, confidence: Confidence) -> None:
        key = (src, dst)
        # 同じ組に direct と heuristic がある場合は、direct を残す
        if self.edges.get(key) is not Confidence.DIRECT:
            self.edges[key] = confidence

    # --- 走査 -------------------------------------------------------------

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for expr in [*node.decorator_list, *node.bases, *(keyword.value for keyword in node.keywords)]:
            self.visit(expr)
        info = self.module.class_infos.get(node)
        self.frames.append(_Frame("class", class_info=info))
        for statement in node.body:
            self.visit(statement)
        self.frames.pop()

    def _visit_function(self, node: FunctionNode) -> None:
        # デコレータ・引数の既定値・注釈は、関数の外側で評価される
        for decorator in node.decorator_list:
            self.visit(decorator)
        self.visit(node.args)
        if node.returns is not None:
            self.visit(node.returns)
        parent = self.frames[-1] if self.frames else None
        class_info: _ClassInfo | None = None
        self_name: str | None = None
        if parent is not None and parent.kind == "class":
            class_info = parent.class_info
            self_name = _first_arg_name(node)
        elif parent is not None:
            class_info = parent.class_info
            self_name = parent.self_name
        self.frames.append(
            _Frame("func", func_id=self.module.node_ids.get(node), class_info=class_info, self_name=self_name)
        )
        for statement in node.body:
            self.visit(statement)
        self.frames.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)

    def visit_Call(self, node: ast.Call) -> None:
        src = self._current_function_id()
        if src is not None:
            for dst, confidence in self._resolve(node.func):
                self._add(src, dst, confidence)
        self.generic_visit(node)

    def _current_function_id(self) -> str | None:
        for frame in reversed(self.frames):
            if frame.kind == "func":
                return frame.func_id
        return None

    # --- 呼び出しの解決（RIP-DD-001 の 3.2 の表） --------------------------

    def _resolve(self, func: ast.expr) -> list[tuple[str, Confidence]]:
        if isinstance(func, ast.Name):
            return self._resolve_name(func.id)
        if isinstance(func, ast.Attribute):
            parts = _flatten_attribute(func)
            if parts is None:
                return self._heuristic(func.attr)
            return self._resolve_attribute(parts)
        return []

    def _direct_for_class(self, info: _ClassInfo) -> list[tuple[str, Confidence]]:
        init = info.methods.get("__init__")
        return [(init, Confidence.DIRECT)] if init is not None else []

    def _resolve_name(self, name: str) -> list[tuple[str, Confidence]]:
        for frame in reversed(self.frames):
            if frame.kind == "func" and frame.func_id is not None:
                local = self.module.local_defs.get(frame.func_id, {}).get(name)
                if local is not None:
                    return [(local, Confidence.DIRECT)]
        if name in self.module.top_funcs:
            return [(self.module.top_funcs[name], Confidence.DIRECT)]
        if name in self.module.top_classes:
            return self._direct_for_class(self.module.top_classes[name])
        alias = self.module.imports.symbol_alias.get(name)
        if alias is not None:
            func_id, class_info = self.index.lookup_top(alias[0], alias[1])
            if func_id is not None:
                return [(func_id, Confidence.DIRECT)]
            if class_info is not None:
                return self._direct_for_class(class_info)
        return []

    def _resolve_attribute(self, parts: list[str]) -> list[tuple[str, Confidence]]:
        root, attr, middle = parts[0], parts[-1], parts[1:-1]
        imports = self.module.imports
        frame = self._nearest_function_frame()

        # self.m() / cls.m()
        if frame is not None and frame.self_name == root and not middle and frame.class_info is not None:
            method = frame.class_info.methods.get(attr)
            if method is not None:
                return [(method, Confidence.DIRECT)]
            return self._heuristic(attr)

        # 同じモジュールのクラス（C.m()）
        if root in self.module.top_classes and not middle:
            method = self.module.top_classes[root].methods.get(attr)
            if method is not None:
                return [(method, Confidence.DIRECT)]
            return self._heuristic(attr)

        # import したモジュール（m.f()、m.C()、m.C.method()）
        if root in imports.module_alias:
            return self._resolve_module_attribute(imports.module_alias[root], middle, attr)

        # from m import C → C.method()
        if root in imports.symbol_alias and not middle:
            module, name = imports.symbol_alias[root]
            _, class_info = self.index.lookup_top(module, name)
            if class_info is not None:
                method = class_info.methods.get(attr)
                if method is not None:
                    return [(method, Confidence.DIRECT)]
                return self._heuristic(attr)
            return []

        # 外部ライブラリ・リポジトリ外に束縛された名前
        if root in imports.external or root in imports.symbol_alias:
            return []

        # 受け手の型が分からない
        return self._heuristic(attr)

    def _resolve_module_attribute(self, module: str, middle: list[str], attr: str) -> list[tuple[str, Confidence]]:
        dotted = ".".join([module, *middle])
        if dotted in self.index.module_files:
            func_id, class_info = self.index.lookup_top(dotted, attr)
            if func_id is not None:
                return [(func_id, Confidence.DIRECT)]
            if class_info is not None:
                return self._direct_for_class(class_info)
            return []
        if middle:
            owner = ".".join([module, *middle[:-1]])
            _, class_info = self.index.lookup_top(owner, middle[-1])
            if class_info is not None:
                method = class_info.methods.get(attr)
                if method is not None:
                    return [(method, Confidence.DIRECT)]
        return []

    def _nearest_function_frame(self) -> _Frame | None:
        for frame in reversed(self.frames):
            if frame.kind == "func":
                return frame
        return None

    def _heuristic(self, attr: str) -> list[tuple[str, Confidence]]:
        """受け手の型が分からない `x.m()` は、名前が m のすべてのメソッドへ heuristic の辺を張る。"""
        if _is_dunder(attr):
            return []
        return [(dst, Confidence.HEURISTIC) for dst in self.index.methods_by_name.get(attr, [])]


# ---------------------------------------------------------------------------
# 公開関数
# ---------------------------------------------------------------------------


def analyze(repo_root: Path) -> PythonAnalysis:
    """リポジトリ内の Python ソースを解析し、シンボル・辺・スキップしたファイルを返す。"""
    modules: dict[str, _Module] = {}
    symbols: list[SymbolNode] = []
    skipped: list[SkippedFile] = []
    seen_ids: set[str] = set()

    for file in _iter_python_files(repo_root):
        try:
            data = (repo_root / file).read_bytes()
        except OSError as exc:
            skipped.append(SkippedFile(file, "E-006", f"読み込めません（{exc.__class__.__name__}）"))
            continue
        try:
            tree = ast.parse(data, filename=file)
        except SyntaxError as exc:
            where = f"{exc.lineno} 行目" if exc.lineno else "位置不明"
            skipped.append(SkippedFile(file, "E-005", f"構文エラー（{where}）: {exc.msg}"))
            continue
        except (ValueError, RecursionError) as exc:
            skipped.append(SkippedFile(file, "E-005", f"構文解析できません（{exc.__class__.__name__}）"))
            continue
        _, package = _module_parts(file)
        module = _Module(file=file, package_parts=package, tree=tree)
        _Collector(module, symbols, seen_ids).visit(tree)
        modules[file] = module

    index = _Index(modules, symbols)
    for module in modules.values():
        _build_imports(module, index)

    edge_map: dict[tuple[str, str], Confidence] = {}
    for module in modules.values():
        visitor = _CallVisitor(module, index)
        visitor.visit(module.tree)
        for key, confidence in visitor.edges.items():
            if edge_map.get(key) is not Confidence.DIRECT:
                edge_map[key] = confidence

    edges = [
        DependencyEdge(src, dst, EdgeType.CALL, confidence)
        for (src, dst), confidence in sorted(edge_map.items(), key=lambda item: (item[0], item[1].value))
    ]
    symbols.sort(key=lambda symbol: (symbol.file, symbol.start_line, symbol.id))
    skipped.sort(key=lambda item: item.path)
    return PythonAnalysis(symbols, edges, skipped)
