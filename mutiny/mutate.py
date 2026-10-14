"""Breaking the code on purpose.

A mutant is a single, plausible wrong version of one piece of code. Run the test
suite against it. If every test still passes, nothing in that suite was checking
the thing you just broke, and the mutant *survived*. A surviving mutant is not a
hypothetical: it is a specific change you could make to production code today
that your tests would wave through.

Two kinds are generated here.

Operator mutations are deterministic and cost nothing: swap a comparison, flip a
boolean, change a constant, drop a call. They are the floor. Every mutation
testing tool does these, and they still find real holes, because the tests that
miss them are usually missing the whole behaviour rather than an edge of it.

Semantic mutations come from a model and are the interesting half: not a flipped
operator but the plausible wrong implementation a tired engineer would actually
write. Those live in `semantic.py`; this module is the part that needs no key and
runs anywhere, which makes it the part the tests can rely on.
"""
import ast
import copy
from dataclasses import dataclass, field

# Comparison swaps. Each maps to the mutations worth trying: the boundary error
# and the inversion. `<` becoming `<=` is the classic off-by-one that a test
# checking only the middle of a range will never notice.
COMPARE_SWAPS = {
    ast.Lt: [ast.LtE, ast.Gt], ast.LtE: [ast.Lt, ast.GtE],
    ast.Gt: [ast.GtE, ast.Lt], ast.GtE: [ast.Gt, ast.LtE],
    ast.Eq: [ast.NotEq], ast.NotEq: [ast.Eq],
    ast.Is: [ast.IsNot], ast.IsNot: [ast.Is],
    ast.In: [ast.NotIn], ast.NotIn: [ast.In],
}

BINOP_SWAPS = {
    ast.Add: [ast.Sub], ast.Sub: [ast.Add],
    ast.Mult: [ast.Div], ast.Div: [ast.Mult],
    ast.FloorDiv: [ast.Div], ast.Mod: [ast.Mult],
}

BOOLOP_SWAPS = {ast.And: ast.Or, ast.Or: ast.And}


@dataclass
class Mutant:
    path: str
    line: int
    col: int
    kind: str            # compare | binop | boolop | constant | return | call
    original: str
    mutated: str
    source: str = field(repr=False, default="")

    @property
    def id(self) -> str:
        # The column is part of the identity because one line can hold two
        # identical sites. `p.stdout[-4000:], p.stderr[-4000:]` in this
        # project's own executor is exactly that, and without the column the
        # two mutants share an id, so a ground truth keyed by id silently
        # merges them and one finding disappears.
        return (f"{self.path}:{self.line}:{self.col}:{self.kind}:"
                f"{self.original}->{self.mutated}")

    def describe(self) -> str:
        return (f"{self.path}:{self.line} changed {self.original} to "
                f"{self.mutated}")


def is_data_module(source: str) -> bool:
    """True when a file is a table rather than code.

    A module that defines no function and no class is data. Mutating it asks
    whether the tests cover every value in a lookup table, which is never the
    question anyone is trying to answer, and the answer is always no.

    This is not a rare shape. wcwidth ships generated Unicode tables, and
    mutating them produced 22,918 of its 25,849 mutants: a run that would have
    taken three hours to report that nobody tests every codepoint in the East
    Asian Width database. Excluding them leaves 2,931 mutants over the code that
    actually decides anything.

    The rule is structural rather than a filename pattern, because "generated"
    is a convention and `table_` is one project's spelling. A file with no
    callable in it cannot have behaviour to break.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return False
    return True


def _annotation_nodes(tree) -> set:
    """Every constant sitting inside a type annotation.

    Annotations are not executed. Blanking a string inside `Literal['a', 'b']`
    changes what a type checker believes and nothing a test can observe, so the
    mutant survives every suite ever written and is unkillable by construction.

    This is not hypothetical noise. Run against python-slugify, a library with a
    genuinely good suite, nine of the twenty four survivors in its core module
    were strings inside `Literal[...]` aliases. They dragged an 89% score down
    and sat in the report next to the real findings, which is the expensive part:
    a reader who checks two of them and finds both meaningless stops reading.

    Same reasoning as docstrings. If a mutation cannot change behaviour, putting
    it in front of someone as a gap in their tests is a lie.
    """
    out = set()
    for node in ast.walk(tree):
        targets = []
        if isinstance(node, ast.AnnAssign) and node.annotation is not None:
            targets.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.returns is not None:
                targets.append(node.returns)
            args = node.args
            for a in (list(args.args) + list(args.posonlyargs)
                      + list(args.kwonlyargs)
                      + [args.vararg, args.kwarg]):
                if a is not None and a.annotation is not None:
                    targets.append(a.annotation)
        for t in targets:
            for sub in ast.walk(t):
                out.add(id(sub))

    # A bare `Name = Literal[...]` alias at module level is an annotation in
    # every sense that matters here, and carries no annotation node to find, so
    # it is matched on the subscript itself.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        val = node.value
        if isinstance(val, ast.Subscript):
            base = val.value
            name = (base.attr if isinstance(base, ast.Attribute)
                    else base.id if isinstance(base, ast.Name) else "")
            if name in ("Literal", "Annotated", "Optional", "Union", "Final",
                        "ClassVar", "TypeAlias"):
                for sub in ast.walk(val):
                    out.add(id(sub))
    return out


def _docstring_nodes(tree) -> set:
    """Every string constant that is a docstring.

    Blanking a docstring is not a breakage. No suite checks them, so every one
    becomes a survivor, and on a well-commented file they swamp the real
    findings and drag the score down for nothing. On Hearth's resolver they were
    the single largest category of "missed" mutants, which made a 29% score
    meaningless.
    """
    out = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
            continue
        body = getattr(node, "body", None)
        if (body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            out.add(id(body[0].value))
    return out


class _Mutator(ast.NodeTransformer):
    """Applies exactly one mutation, chosen by index, and reports what it did.

    One at a time is not a performance compromise, it is the point. Two
    mutations in one run can mask each other, and a surviving pair tells you
    nothing about which of them the tests missed.
    """

    def __init__(self, target_index, skip=None):
        self.target = target_index
        self.seen = -1
        self.applied = None
        self.skip = skip or set()
        self.lines = []          # the line of every site, in index order

    def _hit(self, node):
        self.seen += 1
        self.lines.append(node.lineno)
        return self.seen == self.target

    def visit_Compare(self, node):
        self.generic_visit(node)
        for i, op in enumerate(node.ops):
            for new in COMPARE_SWAPS.get(type(op), []):
                if self._hit(node):
                    out = copy.deepcopy(node)
                    out.ops[i] = new()
                    self.applied = ("compare", _opname(op), _opname(new()),
                                    node.lineno, node.col_offset)
                    return out
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        for new in BINOP_SWAPS.get(type(node.op), []):
            if self._hit(node):
                out = copy.deepcopy(node)
                out.op = new()
                self.applied = ("binop", _opname(node.op), _opname(new()),
                                node.lineno, node.col_offset)
                return out
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        new = BOOLOP_SWAPS.get(type(node.op))
        if new and self._hit(node):
            out = copy.deepcopy(node)
            out.op = new()
            self.applied = ("boolop", _opname(node.op), _opname(new()),
                            node.lineno, node.col_offset)
            return out
        return node

    def visit_Constant(self, node):
        if id(node) in self.skip:
            # Asked once, for every kind of constant. The check used to sit on
            # the string branch alone, so a docstring was safe and `Literal[10]`
            # was not: every number and every boolean inside an annotation was
            # mutated, and an annotation is not executed, so each one survived
            # every suite ever written. `Annotated[int, Gt(0)]` and
            # `Literal[0, 1]` are ordinary in any codebase that validates its
            # inputs, and each one was a finding that no test could ever kill,
            # sitting in the report beside the findings that matter.
            return node
        if isinstance(node.value, bool):
            if self._hit(node):
                self.applied = ("constant", repr(node.value),
                                repr(not node.value), node.lineno,
                                node.col_offset)
                return ast.copy_location(ast.Constant(value=not node.value), node)
        elif isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            # Boundaries, not arbitrary numbers. A test that pins behaviour at a
            # threshold catches these; one that samples the middle does not.
            # Deduped, because the candidates for 1 are 2, 0 and 0. Emitting
            # the same mutant twice reports one finding as two and gives that
            # one change double the weight in the score.
            offered = []
            for new in (node.value + 1, node.value - 1, 0):
                if new == node.value or new in offered:
                    continue
                offered.append(new)
                if self._hit(node):
                    self.applied = ("constant", repr(node.value), repr(new),
                                    node.lineno, node.col_offset)
                    return ast.copy_location(ast.Constant(value=new), node)
        elif isinstance(node.value, str) and node.value:
            if self._hit(node):
                self.applied = ("constant", repr(node.value), "''",
                                node.lineno, node.col_offset)
                return ast.copy_location(ast.Constant(value=""), node)
        return node

    def visit_Return(self, node):
        self.generic_visit(node)
        if node.value is not None and not _is_none(node.value):
            if self._hit(node):
                self.applied = ("return", "the value", "None",
                                node.lineno, node.col_offset)
                return ast.copy_location(ast.Return(value=ast.Constant(None)), node)
        return node


def _opname(op) -> str:
    return {
        ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
        ast.Eq: "==", ast.NotEq: "!=", ast.Is: "is", ast.IsNot: "is not",
        ast.In: "in", ast.NotIn: "not in", ast.Add: "+", ast.Sub: "-",
        ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%",
        ast.And: "and", ast.Or: "or",
    }.get(type(op), type(op).__name__)


def _is_none(node) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def count_sites(source: str) -> int:
    """How many mutations this file offers."""
    tree = ast.parse(source)
    m = _Mutator(-1, skip=_docstring_nodes(tree) | _annotation_nodes(tree))
    m.visit(tree)
    return m.seen + 1


def site_lines(source: str) -> list:
    """The line of every mutation site, by site index, without building any."""
    tree = ast.parse(source)
    m = _Mutator(-1, skip=_docstring_nodes(tree) | _annotation_nodes(tree))
    m.visit(tree)
    return m.lines


def generate(source: str, path: str = "<unknown>", limit: int | None = None,
             want=None):
    """Every single-point mutant of this file, one at a time.

    `want(line)` skips sites on lines it rejects before they are built.
    Building one is a deep copy and an unparse of the whole module, so a merge
    request scoped to one function of a large file would otherwise pay for
    every mutant in the file and keep a handful.
    """
    tree = ast.parse(source)
    lines = site_lines(source)
    total = len(lines)
    out = []
    for i in range(total if limit is None else min(total, limit)):
        if want is not None and not want(lines[i]):
            continue
        # Docstring ids are recomputed per copy, since deepcopy gives new objects.
        work = copy.deepcopy(tree)
        m = _Mutator(i, skip=_docstring_nodes(work) | _annotation_nodes(work))
        mutated = m.visit(work)
        if m.applied is None:
            continue
        kind, orig, new, line, col = m.applied
        ast.fix_missing_locations(mutated)
        try:
            text = ast.unparse(mutated)
        except Exception:
            continue
        out.append(Mutant(path=path, line=line, col=col, kind=kind,
                          original=orig, mutated=new, source=text))
    return out
