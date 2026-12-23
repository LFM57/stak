"""Structured documentation & mnemonic catalog for all Stak v1.0 operators, sigils, and implicits."""

from __future__ import annotations

from dataclasses import dataclass

from .tokens import ALL_OPERATORS


@dataclass(frozen=True, slots=True)
class OperatorDoc:
    """Documentation metadata for a standalone Stak operator or stdlib digraph."""

    symbol: str
    name: str
    category: str
    effect: str
    summary: str
    details: str
    example: str
    mnemonics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ImplicitDoc:
    """Documentation metadata for a built-in implicit variable (`_...`)."""

    name: str
    type_tag: str
    summary: str
    details: str
    example: str


@dataclass(frozen=True, slots=True)
class SigilDoc:
    """Documentation metadata for an attached sigil form."""

    sigil: str
    name: str
    effect: str
    summary: str
    details: str
    example: str
    mnemonics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LiteralDoc:
    """Documentation metadata for hash literals (`#1`, `#0`, `#_`)."""

    lexeme: str
    name: str
    type_tag: str
    summary: str
    mnemonics: tuple[str, ...] = ()


_OPERATORS: tuple[OperatorDoc, ...] = (
    # ── Stack Manipulation (11) ──────────────────────────────────────────────
    OperatorDoc(
        symbol="..",
        name="dup",
        category="stack",
        effect="( a -- a a )",
        summary="Duplicate top of stack (TOS).",
        details="Pushes a second reference to the top stack item without removing the original.",
        example="5 .. *   ;; => 25",
        mnemonics=("dup", "duplicate", "copy"),
    ),
    OperatorDoc(
        symbol="..2",
        name="2dup",
        category="stack",
        effect="( a b -- a b a b )",
        summary="Duplicate top two stack items preserving order.",
        details="Copies the top pair `( a b )` onto the stack as `( a b a b )`.",
        example="1 2 ..2  ;; stack: 1 2 1 2",
        mnemonics=("2dup", "dup2", "duplicate2"),
    ),
    OperatorDoc(
        symbol=".,",
        name="drop",
        category="stack",
        effect="( a -- )",
        summary="Discard top of stack.",
        details="Pops and discards the top stack item.",
        example="1 2 .,   ;; stack: 1",
        mnemonics=("drop", "pop", "discard"),
    ),
    OperatorDoc(
        symbol=".,2",
        name="2drop",
        category="stack",
        effect="( a b -- )",
        summary="Discard top two stack items.",
        details="Pops and discards the top two items on the stack.",
        example="1 2 3 .,2  ;; stack: 1",
        mnemonics=("2drop", "drop2", "discard2"),
    ),
    OperatorDoc(
        symbol="><",
        name="swap",
        category="stack",
        effect="( a b -- b a )",
        summary="Swap top two stack items.",
        details="Exchanges the positions of the top two items on the stack.",
        example="10 3 >< -  ;; => -7 (3 - 10)",
        mnemonics=("swap", "exchange", "flip"),
    ),
    OperatorDoc(
        symbol=".^",
        name="over",
        category="stack",
        effect="( a b -- a b a )",
        summary="Copy second stack item onto TOS.",
        details="Duplicates the item immediately below TOS and pushes it on top.",
        example="1 2 .^   ;; stack: 1 2 1",
        mnemonics=("over", "copy2"),
    ),
    OperatorDoc(
        symbol="~>",
        name="rot",
        category="stack",
        effect="( a b c -- b c a )",
        summary="Rotate top three items left (3rd moves to TOS).",
        details="Brings the third stack item to the top, shifting the top two items down.",
        example="1 2 3 ~>  ;; stack: 2 3 1",
        mnemonics=("rot", "rotate", "rotleft"),
    ),
    OperatorDoc(
        symbol="<~",
        name="unrot",
        category="stack",
        effect="( a b c -- c a b )",
        summary="Rotate top three items right (TOS moves to 3rd).",
        details="Moves the top stack item down to the third position (inverse of `~>`).",
        example="1 2 3 <~  ;; stack: 3 1 2",
        mnemonics=("unrot", "rotright", "rrot"),
    ),
    OperatorDoc(
        symbol=",.",
        name="nip",
        category="stack",
        effect="( a b -- b )",
        summary="Discard second stack item, keeping TOS.",
        details="Removes the item immediately below TOS while leaving TOS intact.",
        example="1 2 ,.   ;; stack: 2",
        mnemonics=("nip", "drop2nd"),
    ),
    OperatorDoc(
        symbol="<>",
        name="tuck",
        category="stack",
        effect="( a b -- b a b )",
        summary="Copy TOS underneath the second item.",
        details="Inserts a duplicate of TOS below the second stack item.",
        example="1 2 <>   ;; stack: 2 1 2",
        mnemonics=("tuck",),
    ),
    OperatorDoc(
        symbol="#?",
        name="depth",
        category="stack",
        effect="( -- int )",
        summary="Push current operand stack depth.",
        details="Pushes the integer count of items currently on the active operand stack.",
        example="10 20 #?  ;; stack: 10 20 2",
        mnemonics=("depth", "stackdepth", "stacklen"),
    ),
    # ── Arithmetic & Polymorphic Operators (8) ───────────────────────────────
    OperatorDoc(
        symbol="+",
        name="add",
        category="arith",
        effect="( a b -- res )",
        summary="Add numbers, concatenate strings/lists, or merge maps.",
        details=(
            "Polymorphic operator:\n"
            "- `( num num -- num )`: numeric addition\n"
            "- `( str str -- str )`: string concatenation\n"
            "- `( list list -- list )`: non-mutating list concatenation\n"
            "- `( map map -- map )`: non-mutating map merge (right keys win)"
        ),
        example='1 2 +           ;; => 3\n"hi " "sk" +    ;; => "hi sk"',
        mnemonics=("add", "plus", "concat", "merge"),
    ),
    OperatorDoc(
        symbol="-",
        name="sub",
        category="arith",
        effect="( a b -- res )",
        summary="Subtract numbers, strip substring, diff lists, or drop map key.",
        details=(
            "Polymorphic operator:\n"
            "- `( num num -- num )`: numeric subtraction (`a - b`)\n"
            "- `( str str -- str )`: remove all occurrences of substring `b`\n"
            "- `( list list -- list )`: elements of `a` not in `b` (order preserved)\n"
            "- `( map key -- map )`: copy of map `a` without key `b`"
        ),
        example="10 3 -          ;; => 7\n{ 1 2 3 } { 2 } -  ;; => { 1 3 }",
        mnemonics=("sub", "subtract", "minus", "diff", "remove"),
    ),
    OperatorDoc(
        symbol="*",
        name="mul",
        category="arith",
        effect="( a b -- res )",
        summary="Multiply numbers or repeat string/list `n` times.",
        details=(
            "Polymorphic operator:\n"
            "- `( num num -- num )`: numeric multiplication\n"
            "- `( str int -- str )`: repeat string `max(b, 0)` times\n"
            "- `( list int -- list )`: repeat list `max(b, 0)` times"
        ),
        example='6 7 *      ;; => 42\n"ab" 3 *   ;; => "ababab"',
        mnemonics=("mul", "multiply", "times", "repeatstr"),
    ),
    OperatorDoc(
        symbol="/",
        name="div-or-fold",
        category="arith",
        effect="( a b -- res ) | ( seq init [fn] -- acc )",
        summary="Float divide, split string, chunk list, or fold/reduce sequence.",
        details=(
            "Polymorphic operator:\n"
            "- `( num num -- float )`: floating-point division (raises `StakValueError` on 0)\n"
            "- `( str str -- list )`: split string by delimiter (`\"\"` splits chars)\n"
            "- `( list int -- list )`: split list into chunks of size `b`\n"
            "- `( seq init [fn] -- acc )`: **fold / reduce** left starting from `init` (`_i` bound)"
        ),
        example='{ 1 2 3 4 } 0 [ + ] /   ;; => 10\n"a,b,c" "," /           ;; => { "a" "b" "c" }',
        mnemonics=("div", "divide", "split", "chunk", "fold", "reduce"),
    ),
    OperatorDoc(
        symbol="//",
        name="floordiv-or-fold1",
        category="arith",
        effect="( num num -- num ) | ( seq [fn] -- acc )",
        summary="Floor division or fold1 (reduce without initial value).",
        details=(
            "Polymorphic operator:\n"
            "- `( num num -- num )`: floor division (`a // b`)\n"
            "- `( seq [fn] -- acc )`: **fold1** using `seq[0]` as initial accumulator (raises `StakValueError` if empty)"
        ),
        example="7 2 //              ;; => 3\n{ 1 2 3 4 } [ + ] //  ;; => 10",
        mnemonics=("floordiv", "idiv", "fold1", "reduce1"),
    ),
    OperatorDoc(
        symbol="%",
        name="mod",
        category="arith",
        effect="( num num -- num )",
        summary="Modulo / remainder (`a % b`).",
        details="Computes `a % b` for numeric operands. Raises `StakValueError` if divisor is 0.",
        example="15 4 %   ;; => 3",
        mnemonics=("mod", "modulo", "rem", "remainder"),
    ),
    OperatorDoc(
        symbol="**",
        name="pow",
        category="arith",
        effect="( num num -- num )",
        summary="Exponentiation (`a ** b`).",
        details="Raises `a` to the power `b`.",
        example="2 10 **  ;; => 1024",
        mnemonics=("pow", "power", "exp"),
    ),
    OperatorDoc(
        symbol="~-",
        name="neg-or-rev",
        category="arith",
        effect="( val -- val' )",
        summary="Negate a number or reverse a string/list.",
        details=(
            "Polymorphic unary operator:\n"
            "- `( num -- num )`: arithmetic negation (`-a`)\n"
            "- `( str -- str )`: reversed string\n"
            "- `( list -- list )`: new reversed list"
        ),
        example='5 ~-        ;; => -5\n"stak" ~-   ;; => "kats"',
        mnemonics=("neg", "negate", "rev", "reverse"),
    ),
    # ── Comparison, Logic & Membership (11) ──────────────────────────────────
    OperatorDoc(
        symbol="==",
        name="eq",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Strict value equality (`#1 != 1`, `1 == 1.0`).",
        details="Compares two values recursively. Booleans never equal ints (`#1 == 1` is `#0`); records compare nominally.",
        example="1 1.0 ==  ;; => #1\n#1 1 ==   ;; => #0",
        mnemonics=("eq", "equal", "equals"),
    ),
    OperatorDoc(
        symbol="!=",
        name="neq",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Strict value inequality.",
        details="Logical inverse of `==`.",
        example="1 2 !=    ;; => #1",
        mnemonics=("neq", "notequal", "ne"),
    ),
    OperatorDoc(
        symbol="<",
        name="lt",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Less than (`a < b`).",
        details="Compares two numbers or two strings; mixed or incompatible types raise `StakTypeError`.",
        example="3 5 <     ;; => #1",
        mnemonics=("lt", "less", "lessthan"),
    ),
    OperatorDoc(
        symbol="<=",
        name="le",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Less than or equal (`a <= b`).",
        details="Compares two numbers or two strings.",
        example="5 5 <=    ;; => #1",
        mnemonics=("le", "lte", "lessequal"),
    ),
    OperatorDoc(
        symbol=">",
        name="gt",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Greater than (`a > b`).",
        details="Compares two numbers or two strings.",
        example="5 3 >     ;; => #1",
        mnemonics=("gt", "greater", "greaterthan"),
    ),
    OperatorDoc(
        symbol=">=",
        name="ge",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Greater than or equal (`a >= b`).",
        details="Compares two numbers or two strings.",
        example="5 5 >=    ;; => #1",
        mnemonics=("ge", "gte", "greaterequal"),
    ),
    OperatorDoc(
        symbol="&&",
        name="and",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Logical AND (short-circuits if both operands are quotations).",
        details=(
            "Computes logical AND of truthiness.\n"
            "When **both** operands are quotations `[q1] [q2] &&`, executes `[q1]` first and skips `[q2]` if falsy."
        ),
        example="[ x 0 > ] [ 10 x / 2 > ] &&",
        mnemonics=("and", "land", "shortcircuitand"),
    ),
    OperatorDoc(
        symbol="||",
        name="or",
        category="cmp_logic",
        effect="( a b -- bool )",
        summary="Logical OR (short-circuits if both operands are quotations).",
        details=(
            "Computes logical OR of truthiness.\n"
            "When **both** operands are quotations `[q1] [q2] ||`, executes `[q1]` first and skips `[q2]` if truthy."
        ),
        example="[ x 0 == ] [ x 10 > ] ||",
        mnemonics=("or", "lor", "shortcircuitor"),
    ),
    OperatorDoc(
        symbol="!",
        name="not",
        category="cmp_logic",
        effect="( a -- bool )",
        summary="Logical NOT of truthiness.",
        details="Returns `#1` if `a` is falsy (`#0`, `#_`, `0`, `0.0`, `\"\"`, `{}`, `%{}`), else `#0`.",
        example="#0 !      ;; => #1",
        mnemonics=("not", "lnot", "negatebool"),
    ),
    OperatorDoc(
        symbol="??",
        name="coalesce",
        category="cmp_logic",
        effect="( a b -- a|b )",
        summary="Null coalescing: returns `b` only if `a` is `#_` (null).",
        details="Preserves falsy non-null values like `#0`, `0`, and `\"\"`; substitutes `b` only when `a` is `#_`.",
        example='#_ "default" ??   ;; => "default"\n0 99 ??           ;; => 0',
        mnemonics=("coalesce", "nullish", "default", "orelse"),
    ),
    OperatorDoc(
        symbol="~=",
        name="in",
        category="cmp_logic",
        effect="( val seq -- bool )",
        summary="Membership test (`val` in `str`/`list`/`map`).",
        details="Checks substring containment in `str`, item membership in `list`, or key presence in `map`.",
        example='"a" "stak" ~=      ;; => #1\n2 { 1 2 3 } ~=     ;; => #1',
        mnemonics=("in", "contains", "member", "has", "includes"),
    ),
    # ── Control Flow & Higher-Order Combinators (15) ─────────────────────────
    OperatorDoc(
        symbol="@",
        name="call",
        category="control",
        effect="( [q] -- ... )",
        summary="Execute quotation on top of stack.",
        details="Pops a quotation `[q]` and invokes it on the active operand stack.",
        example="[ 2 3 + ] @   ;; => 5",
        mnemonics=("call", "eval", "exec", "invoke", "apply"),
    ),
    OperatorDoc(
        symbol="?:",
        name="if-else",
        category="control",
        effect="( cond [t] [f] -- ... )",
        summary="Conditional if / else branch.",
        details="Pops `cond`, `[t]`, and `[f]`; runs `[t]` if `cond` is truthy, otherwise runs `[f]`.",
        example='x 0 > [ "pos" ] [ "non-pos" ] ?:',
        mnemonics=("if", "ifelse", "branch", "cond", "ternary"),
    ),
    OperatorDoc(
        symbol="?.",
        name="when",
        category="control",
        effect="( cond [t] -- ... )",
        summary="Run quotation when condition is truthy.",
        details="Pops `cond` and `[t]`; executes `[t]` if `cond` is truthy, otherwise does nothing.",
        example='debug [ "debug on" << ] ?.',
        mnemonics=("when", "ifonly", "iftrue"),
    ),
    OperatorDoc(
        symbol="?!",
        name="unless",
        category="control",
        effect="( cond [f] -- ... )",
        summary="Run quotation unless condition is truthy (if falsy).",
        details="Pops `cond` and `[f]`; executes `[f]` only when `cond` is falsy.",
        example='ok [ "failed" << ] ?!',
        mnemonics=("unless", "ifnot", "iffalse"),
    ),
    OperatorDoc(
        symbol="@:",
        name="while",
        category="control",
        effect="( [cond] [body] -- ... )",
        summary="While loop: run `[body]` while `[cond]` yields truthy.",
        details="Repeatedly evaluates `[cond]`, pops truthiness, and executes `[body]` while truthy.",
        example="0 ::i [ i 5 < ] [ i << i 1 + :=i ] @:",
        mnemonics=("while", "loop"),
    ),
    OperatorDoc(
        symbol="#:",
        name="repeat",
        category="control",
        effect="( n [body] -- ... )",
        summary="Repeat `[body]` `n` times (`_i` bound to `0..n-1`).",
        details="Executes `[body]` `max(n, 0)` times on the active stack with implicit `_i` bound to the 0-based iteration index.",
        example='3 [ "step {_i}" << ] #:',
        mnemonics=("repeat", "times", "for", "forn"),
    ),
    OperatorDoc(
        symbol="~:",
        name="map",
        category="control",
        effect="( seq [fn] -- list )",
        summary="Map `[fn]` over each item of `seq` (`_i` bound).",
        details="Evaluates `[fn]` for each item on an isolated sub-stack (must leave exactly 1 value) and collects the resulting list.",
        example="{ 1 2 3 } [ .. * ] ~:   ;; => { 1 4 9 }",
        mnemonics=("map", "transform", "collect"),
    ),
    OperatorDoc(
        symbol="?~",
        name="filter",
        category="control",
        effect="( seq [pred] -- list )",
        summary="Filter `seq` keeping items where `[pred]` is truthy (`_i` bound).",
        details="Evaluates `[pred]` for each item on an isolated sub-stack (must leave 1 boolean/value) and keeps items where truthy.",
        example="{ 1 2 3 4 } [ 2 % 0 == ] ?~   ;; => { 2 4 }",
        mnemonics=("filter", "select", "where", "keepif"),
    ),
    OperatorDoc(
        symbol="!:",
        name="each",
        category="control",
        effect="( seq [body] -- ... )",
        summary="Execute `[body]` for each item of `seq` (`_i` bound).",
        details="Side-effect iteration: pushes each item onto the active stack and runs `[body]` with `_i` bound to index.",
        example='{ "a" "b" } [ :x "{_i}: {x}" << ] !:',
        mnemonics=("each", "foreach", "for", "iter"),
    ),
    OperatorDoc(
        symbol="|>",
        name="dip",
        category="control",
        effect="( x [q] -- ... x )",
        summary="Temporarily hide `x`, execute `[q]`, then restore `x` on top.",
        details="Pops `[q]` and `x`, executes `[q]` on the stack beneath `x`, and pushes `x` back onto TOS.",
        example="1 2 3 [ + ] |>   ;; stack: 3 3",
        mnemonics=("dip", "under"),
    ),
    OperatorDoc(
        symbol="<|",
        name="keep",
        category="control",
        effect="( x [q] -- ... x )",
        summary="Apply `[q]` to `x` while preserving `x` on top afterward.",
        details="Pops `[q]`, saves a copy of `x` while leaving `x` for `[q]` to consume, runs `[q]`, then restores `x` on top.",
        example="5 [ 2 * ] <|   ;; stack: 10 5",
        mnemonics=("keep", "preserve"),
    ),
    OperatorDoc(
        symbol="|:",
        name="bi",
        category="control",
        effect="( x [q1] [q2] -- ... )",
        summary="Apply two quotations `[q1]` and `[q2]` to the same value `x`.",
        details="Pops `[q2]`, `[q1]`, and `x`; pushes `x` and runs `[q1]`, then pushes `x` and runs `[q2]`.",
        example="5 [ 1 - ] [ 1 + ] |:   ;; stack: 4 6",
        mnemonics=("bi", "cleave", "fanout", "both"),
    ),
    OperatorDoc(
        symbol="!?",
        name="try-catch",
        category="control",
        effect="( [risky] [handler] -- ... )",
        summary="Run `[risky]`; on error unwind stack and run `[handler]` with `_err`.",
        details=(
            "Executes `[risky]`. If any `StakError` is raised, unwinds partial pushes made inside `[risky]` "
            "and invokes `[handler]` with implicit `_err` bound to `%{ \"kind\" ... \"msg\" ... \"file\" ... \"line\" ... \"col\" ... }`."
        ),
        example='[ 1 0 / ] [ _err .msg << ] !?',
        mnemonics=("try", "catch", "trycatch", "rescue", "except"),
    ),
    OperatorDoc(
        symbol="!!",
        name="throw",
        category="control",
        effect="( msg -- )",
        summary="Raise a `StakUserError` with message `msg`.",
        details="Pops a message (stringified if needed) and raises `StakUserError`, catchable by `!?`.",
        example='"invalid input" !!',
        mnemonics=("throw", "raise", "error", "panic", "fail"),
    ),
    OperatorDoc(
        symbol="^!",
        name="return",
        category="control",
        effect="( -- )",
        summary="Early return from the enclosing named word.",
        details="Immediately exits the nearest enclosing named `Word`, still validating its exit stack-effect contract.",
        example="[ :n n 0 <= [ 0 ^! ] ?. n 2 * ] ( n:int -- res:int ) =: ClampDouble",
        mnemonics=("return", "ret", "earlyreturn"),
    ),
    # ── Definitions, Imports & Python FFI Callables (6) ──────────────────────
    OperatorDoc(
        symbol="=:",
        name="def-word",
        category="def_import_ffi",
        effect="[ body ] [contract] =: WordName",
        summary="Define a named PascalCase word (postfix).",
        details="Defines a reusable named word immediately after a quotation `[ body ]` and optional stack-effect contract `( in -- out )`.",
        example="[ .. * ] ( n:num -- sq:num ) =: Square",
        mnemonics=("def", "define", "fn", "func", "function", "word"),
    ),
    OperatorDoc(
        symbol="^=",
        name="def-record",
        category="def_import_ffi",
        effect='{ "f1" "f2" } ^= RecordName',
        summary="Define a nominal PascalCase record type (postfix).",
        details="Declares a nominal record type with ordered field names. Construct with `^Name`, test with `?Name`.",
        example='{ "x" "y" } ^= Vec\n3 4 ^Vec :v',
        mnemonics=("record", "struct", "class", "type", "defrecord"),
    ),
    OperatorDoc(
        symbol="=>",
        name="import-stak",
        category="def_import_ffi",
        effect='"./mod.sk" => MOD',
        summary="Import a local `.sk` module into an ALL_CAPS namespace.",
        details="Resolves relative to the importing file (or `STAK_PATH`), caches exports, and binds `MOD` for `MOD.Word`, `MOD.CONST`, `MOD.^Rec`.",
        example='"./utils.sk" => UTILS\n10 UTILS.Double <<',
        mnemonics=("import", "require", "include", "use", "module"),
    ),
    OperatorDoc(
        symbol="=%",
        name="import-py",
        category="def_import_ffi",
        effect='"pkg.mod" =% MOD',
        summary="Import a Python 3 module into an ALL_CAPS alias.",
        details="Imports any Python stdlib or installed package via `importlib.import_module` and binds it to `MOD`.",
        example='"math" =% MATH\n{ 16 } MATH .sqrt>> <<',
        mnemonics=("importpy", "pyimport", "python", "ffi"),
    ),
    OperatorDoc(
        symbol="@>",
        name="py-call",
        category="def_import_ffi",
        effect="( args:list py_fn -- res )",
        summary="Invoke a bare Python callable with positional arguments.",
        details="Pops a Python callable and a list of positional args, invokes `py_fn(*args)`, and pushes the return value.",
        example='{ 10 20 } py_fn @>',
        mnemonics=("pycall", "callpy", "fficall"),
    ),
    OperatorDoc(
        symbol="@%>",
        name="py-call-kw",
        category="def_import_ffi",
        effect="( args:list kwargs:map py_fn -- res )",
        summary="Invoke a bare Python callable with positional and keyword arguments.",
        details="Pops a Python callable, keyword-args map, and positional-args list, then invokes `py_fn(*args, **kwargs)`.",
        example='{ data } %{ "indent" 2 } dumps_fn @%>',
        mnemonics=("pycallkw", "callpykw", "kwargs"),
    ),
    # ── Collections, Strings & Ranges (17) ───────────────────────────────────
    OperatorDoc(
        symbol="#",
        name="len",
        category="collections",
        effect="( seq -- int )",
        summary="Length of a string, list, map, or record field count.",
        details="Returns the integer length of `str`, `list`, `map`, or the number of fields in a `StakRecord`.",
        example="{ 10 20 30 } #   ;; => 3",
        mnemonics=("len", "length", "size", "count"),
    ),
    OperatorDoc(
        symbol="$",
        name="get",
        category="collections",
        effect="( seq key -- val )",
        summary="Index lookup (`str`/`list`, negative indices ok) or map key lookup.",
        details="Retrieves element at index or key. Raises `StakKeyError` on out-of-bounds index or missing map key.",
        example='{ 10 20 30 } -1 $   ;; => 30\n%{ "a" 1 } "a" $   ;; => 1',
        mnemonics=("get", "index", "at", "lookup", "nth"),
    ),
    OperatorDoc(
        symbol="$:",
        name="slice",
        category="collections",
        effect="( seq start end -- sub )",
        summary="Slice a string or list (`#_` means open start or end).",
        details="Returns `seq[start:end]` for `str` or `list`. Pass `#_` for open bounds (e.g. `xs 2 #_ $:` for `xs[2:]`).",
        example="{ 10 20 30 40 } 1 3 $:   ;; => { 20 30 }",
        mnemonics=("slice", "substr", "substring", "sublist"),
    ),
    OperatorDoc(
        symbol="..>",
        name="range-excl",
        category="collections",
        effect="( start:int end:int -- list )",
        summary="Exclusive integer range `[start, end)`.",
        details="Builds a list of integers from `start` up to `end - 1` (empty list if `start >= end`).",
        example="0 5 ..>   ;; => { 0 1 2 3 4 }",
        mnemonics=("range", "rangeexcl", "iota"),
    ),
    OperatorDoc(
        symbol="..=",
        name="range-incl",
        category="collections",
        effect="( start:int end:int -- list )",
        summary="Inclusive integer range `[start, end]`.",
        details="Builds a list of integers from `start` through `end` inclusive (empty list if `start > end`).",
        example="1 5 ..=   ;; => { 1 2 3 4 5 }",
        mnemonics=("rangeincl", "range", "inclusive", "upto"),
    ),
    OperatorDoc(
        symbol="<+",
        name="append",
        category="collections",
        effect="( list val -- list' )",
        summary="Return a new list with `val` appended at the end (non-mutating).",
        details="Non-mutating append; original list is unchanged. Use `!<+` for in-place mutation.",
        example="{ 1 2 } 3 <+   ;; => { 1 2 3 }",
        mnemonics=("append", "snoc", "pushcopy", "addend"),
    ),
    OperatorDoc(
        symbol="+>",
        name="prepend",
        category="collections",
        effect="( val list -- list' )",
        summary="Return a new list with `val` prepended at the front (non-mutating).",
        details="Non-mutating prepend (`[val, *list]`); note operand order `( val list -- list' )`.",
        example="0 { 1 2 } +>   ;; => { 0 1 2 }",
        mnemonics=("prepend", "cons", "unshift"),
    ),
    OperatorDoc(
        symbol="^<",
        name="sort-asc",
        category="collections",
        effect="( list -- list' ) | ( list [key] -- list' )",
        summary="Sort list ascending (non-mutating; optional `[key]` quotation).",
        details="Returns a new ascending-sorted list. If TOS is a quotation `[key]`, sorts by the key computed for each item.",
        example="{ 3 1 2 } ^<              ;; => { 1 2 3 }\nusers [ .age ] ^<",
        mnemonics=("sort", "sortasc", "ascending", "orderby"),
    ),
    OperatorDoc(
        symbol="^>",
        name="sort-desc",
        category="collections",
        effect="( list -- list' ) | ( list [key] -- list' )",
        summary="Sort list descending (non-mutating; optional `[key]` quotation).",
        details="Returns a new descending-sorted list. If TOS is a quotation `[key]`, sorts by that key in descending order.",
        example="{ 3 1 2 } ^>              ;; => { 3 2 1 }\nentries [ 1 $ ] ^>",
        mnemonics=("sortdesc", "descending", "rsort"),
    ),
    OperatorDoc(
        symbol="%-",
        name="keys",
        category="collections",
        effect="( map|rec -- list )",
        summary="Return list of keys of a map or field names of a record.",
        details="Extracts all keys from a map (or ordered field names from a record) as a new list.",
        example='%{ "a" 1 "b" 2 } %-   ;; => { "a" "b" }',
        mnemonics=("keys", "fields"),
    ),
    OperatorDoc(
        symbol="%+",
        name="values",
        category="collections",
        effect="( map|rec -- list )",
        summary="Return list of values of a map or field values of a record.",
        details="Extracts all values from a map (or field values from a record) as a new list.",
        example='%{ "a" 1 "b" 2 } %+   ;; => { 1 2 }',
        mnemonics=("values", "vals"),
    ),
    OperatorDoc(
        symbol="%:",
        name="entries",
        category="collections",
        effect="( map|rec -- list )",
        summary="Return list of `[key, val]` 2-element lists.",
        details="Converts a map or record into a list of `{ key val }` pairs.",
        example='%{ "a" 1 } %:   ;; => { { "a" 1 } }',
        mnemonics=("entries", "items", "pairs"),
    ),
    OperatorDoc(
        symbol="++",
        name="join",
        category="collections",
        effect="( list sep:str -- str )",
        summary="Join list items into a string separated by `sep`.",
        details="Stringifies each element via `>s` and joins them with `sep`.",
        example='{ "a" "b" "c" } ", " ++   ;; => "a, b, c"',
        mnemonics=("join", "implode"),
    ),
    OperatorDoc(
        symbol="~|",
        name="trim",
        category="collections",
        effect="( str -- str )",
        summary="Trim leading and trailing whitespace (`str.strip()`).",
        details="Removes leading and trailing whitespace characters from a string.",
        example='"  hello  " ~|   ;; => "hello"',
        mnemonics=("trim", "strip"),
    ),
    OperatorDoc(
        symbol="~^",
        name="upper",
        category="collections",
        effect="( str -- str )",
        summary="Convert string to uppercase.",
        details="Returns an uppercase copy of the string (`str.upper()`).",
        example='"stak" ~^   ;; => "STAK"',
        mnemonics=("upper", "uppercase", "toupper"),
    ),
    OperatorDoc(
        symbol="~_",
        name="lower",
        category="collections",
        effect="( str -- str )",
        summary="Convert string to lowercase.",
        details="Returns a lowercase copy of the string (`str.lower()`).",
        example='"STAK" ~_   ;; => "stak"',
        mnemonics=("lower", "lowercase", "tolower"),
    ),
    OperatorDoc(
        symbol="~/",
        name="replace",
        category="collections",
        effect="( str old:str new:str -- str )",
        summary="Replace all occurrences of `old` with `new` in `str`.",
        details="Plain substring replacement (`str.replace(old, new)`). Use `/~` for regex replacement.",
        example='"foo bar foo" "foo" "baz" ~/   ;; => "baz bar baz"',
        mnemonics=("replace", "subst", "strreplace"),
    ),
    # ── Explicit Mutating Operators (4) ──────────────────────────────────────
    OperatorDoc(
        symbol="!<+",
        name="mut-push",
        category="mutating",
        effect="( list val -- )",
        summary="Append `val` to `list` in place (`list.append`).",
        details="Mutates the list directly in place and leaves nothing on the stack.",
        example="xs 42 !<+",
        mnemonics=("push", "mutappend", "appendmut", "mutpush"),
    ),
    OperatorDoc(
        symbol="!<-",
        name="mut-pop",
        category="mutating",
        effect="( list -- val )",
        summary="Pop and return the last item from `list` in place.",
        details="Removes the last element from `list` in place and pushes it onto the stack. Raises `StakValueError` on empty list.",
        example="xs !<- :last",
        mnemonics=("pop", "mutpop", "popback"),
    ),
    OperatorDoc(
        symbol="!:=",
        name="mut-set",
        category="mutating",
        effect="( seq key val -- )",
        summary="Set `seq[key] = val` in place on a list or map.",
        details="Mutates an existing list index or sets a map key in place.",
        example='counts "err" 1 !:=',
        mnemonics=("set", "mutset", "put", "assign"),
    ),
    OperatorDoc(
        symbol="!-",
        name="mut-del",
        category="mutating",
        effect="( seq key -- )",
        summary="Delete index or key from a list or map in place.",
        details="Removes `seq[key]` in place. Raises `StakKeyError` if out of bounds or missing.",
        example='cfg "tmp" !-',
        mnemonics=("del", "delete", "mutdel", "removekey"),
    ),
    # ── Type Conversions & Inspection (7) ────────────────────────────────────
    OperatorDoc(
        symbol=">i",
        name="to-int",
        category="conversion",
        effect="( val -- int )",
        summary="Convert value to integer (`int`).",
        details="Converts `int`, `float` (truncates toward 0), base-10 `str`, or `bool` (`#1`→`1`, `#0`→`0`) to `int`.",
        example='"42" >i   ;; => 42',
        mnemonics=("int", "toint", "parseint"),
    ),
    OperatorDoc(
        symbol=">f",
        name="to-float",
        category="conversion",
        effect="( val -- float )",
        summary="Convert value to floating-point number (`float`).",
        details="Converts `int`, `float`, or numeric `str` to `float`.",
        example='"3.14" >f   ;; => 3.14',
        mnemonics=("float", "tofloat", "parsefloat"),
    ),
    OperatorDoc(
        symbol=">s",
        name="to-str",
        category="conversion",
        effect="( val -- str )",
        summary="Convert value to its human-readable Stak string.",
        details="Leaves `str` unchanged; formats `#1`/`#0`/`#_`, numbers, lists, maps, records, and Python objects as strings.",
        example="42 >s   ;; => \"42\"",
        mnemonics=("str", "tostr", "string", "tostring"),
    ),
    OperatorDoc(
        symbol=">b",
        name="to-bool",
        category="conversion",
        effect="( val -- bool )",
        summary="Convert any value to `#1` or `#0` using truthiness rules.",
        details="Falsy values (`#0`, `#_`, `0`, `0.0`, `\"\"`, `{}`, `%{}`) become `#0`; everything else becomes `#1`.",
        example="1 >b   ;; => #1",
        mnemonics=("bool", "tobool", "truthy"),
    ),
    OperatorDoc(
        symbol=">l",
        name="to-list",
        category="conversion",
        effect="( val -- list )",
        summary="Convert string, list, map, or Python iterable to a list.",
        details="Converts `str` to a list of characters, shallow-copies a `list`, turns `map` into `[k, v]` entries, or collects a Python iterable.",
        example='"abc" >l   ;; => { "a" "b" "c" }',
        mnemonics=("list", "tolist", "chars"),
    ),
    OperatorDoc(
        symbol=">m",
        name="to-map",
        category="conversion",
        effect="( val -- map )",
        summary="Convert `[k, v]` pair list, map, or Record to a map.",
        details="Builds a map from 2-element pairs, shallow-copies a map, or converts a `StakRecord` into a field dict.",
        example='{ { "a" 1 } } >m   ;; => %{ "a" 1 }',
        mnemonics=("map", "tomap", "dict", "todict"),
    ),
    OperatorDoc(
        symbol="??t",
        name="typeof",
        category="conversion",
        effect="( val -- str )",
        summary="Push the runtime type tag string of `val`.",
        details='Returns `"int"`, `"float"`, `"str"`, `"bool"`, `"null"`, `"list"`, `"map"`, `"quot"`, `"rec:Name"`, or `"py"`.',
        example='42 ??t   ;; => "int"',
        mnemonics=("type", "typeof", "typetag"),
    ),
    # ── Console I/O (5) ──────────────────────────────────────────────────────
    OperatorDoc(
        symbol="<<",
        name="println",
        category="io",
        effect="( val -- )",
        summary="Print value to stdout followed by a newline.",
        details="Formats TOS via `>s` and writes it to stdout with a trailing `\\n`.",
        example='"Hello, Stak!" <<',
        mnemonics=("println", "print", "puts", "echo", "log", "stdout"),
    ),
    OperatorDoc(
        symbol="<.",
        name="print",
        category="io",
        effect="( val -- )",
        summary="Print value to stdout without a trailing newline (flushed).",
        details="Formats TOS via `>s`, writes it to stdout without `\\n`, and flushes stdout.",
        example='"Loading..." <.',
        mnemonics=("print", "write", "stdoutinline"),
    ),
    OperatorDoc(
        symbol="<!",
        name="eprintln",
        category="io",
        effect="( val -- )",
        summary="Print value to stderr followed by a newline.",
        details="Formats TOS via `>s` and writes it to stderr with a trailing `\\n`.",
        example='"Error: missing file" <!',
        mnemonics=("stderr", "eprintln", "eprint", "printerr"),
    ),
    OperatorDoc(
        symbol="?>",
        name="readline",
        category="io",
        effect="( -- str|null )",
        summary="Read one line from stdin (`#_` on EOF).",
        details="Reads a single line from stdin stripping the trailing newline; pushes `#_` at EOF.",
        example="?> :line",
        mnemonics=("readline", "input", "stdin", "gets"),
    ),
    OperatorDoc(
        symbol="?>p",
        name="prompt",
        category="io",
        effect="( prompt:str -- str|null )",
        summary="Print prompt without newline and read one line from stdin.",
        details="Writes `prompt` to stdout, flushes, and reads a line from stdin (`#_` on EOF).",
        example='"Name: " ?>p :name',
        mnemonics=("prompt", "input", "ask"),
    ),
    # ── Filesystem (`$` Domain, 8) ───────────────────────────────────────────
    OperatorDoc(
        symbol="$<",
        name="read-file",
        category="fs",
        effect="( path:str -- str )",
        summary="Read an entire UTF-8 file as a string.",
        details="Reads all text from `path`. Raises `StakIOError` if the file cannot be read.",
        example='"README.md" $< :text',
        mnemonics=("readfile", "read", "slurp", "cat", "fsread"),
    ),
    OperatorDoc(
        symbol="$>",
        name="write-file",
        category="fs",
        effect="( content:str path:str -- )",
        summary="Write string `content` to `path` (overwriting).",
        details="Creates or truncates `path` and writes UTF-8 `content`. Raises `StakIOError` on failure.",
        example='"hello\\n" "out.txt" $>',
        mnemonics=("writefile", "write", "save", "fswrite"),
    ),
    OperatorDoc(
        symbol="$>>",
        name="append-file",
        category="fs",
        effect="( content:str path:str -- )",
        summary="Append string `content` to `path` (creates if missing).",
        details="Opens `path` in append mode and writes UTF-8 `content`.",
        example='"log line\\n" "app.log" $>>',
        mnemonics=("appendfile", "fsappend"),
    ),
    OperatorDoc(
        symbol="$?",
        name="exists",
        category="fs",
        effect="( path:str -- bool )",
        summary="Check whether a file or directory exists.",
        details="Pushes `#1` if `path` exists on disk, otherwise `#0`.",
        example='"config.json" $? [ "found" << ] ?.',
        mnemonics=("exists", "fileexists", "fsexists"),
    ),
    OperatorDoc(
        symbol="$*",
        name="listdir",
        category="fs",
        effect="( dir_path:str -- list )",
        summary="List sorted entry names in a directory.",
        details="Returns a sorted list of filenames/subdirectories in `dir_path`.",
        example='"." $* [ << ] !:',
        mnemonics=("listdir", "ls", "readdir", "dir"),
    ),
    OperatorDoc(
        symbol="$+",
        name="mkdir",
        category="fs",
        effect="( dir_path:str -- )",
        summary="Create a directory and any missing parents (`mkdir -p`).",
        details="Creates `dir_path` recursively (`exist_ok=True`).",
        example='"build/out" $+',
        mnemonics=("mkdir", "makedirs", "createdir"),
    ),
    OperatorDoc(
        symbol="$-",
        name="rm-file",
        category="fs",
        effect="( path:str -- )",
        summary="Delete a file at `path`.",
        details="Unlinks the file at `path`. Raises `StakIOError` if missing or if `path` is a directory.",
        example='"tmp.txt" $-',
        mnemonics=("rm", "removefile", "unlink", "deletefile"),
    ),
    OperatorDoc(
        symbol="$/",
        name="path-join",
        category="fs",
        effect="( base:str part:str -- path:str )",
        summary="Join two filesystem path segments (`os.path.join`).",
        details="Joins `base` and `part` using the platform path separator.",
        example='"src" "main.sk" $/   ;; => "src/main.sk"',
        mnemonics=("pathjoin", "joinpath"),
    ),
    # ── JSON (`%` Domain, 3) ─────────────────────────────────────────────────
    OperatorDoc(
        symbol="%<",
        name="json-parse",
        category="json",
        effect="( json_str:str -- val )",
        summary="Parse a JSON string into native Stak values.",
        details="Decodes JSON objects/arrays/primitives into Stak maps, lists, strings, numbers, bools, and `#_`.",
        example='\'{"a": 1}\' %< .a <<',
        mnemonics=("jsonparse", "fromjson", "parsejson", "jsonloads"),
    ),
    OperatorDoc(
        symbol="%>",
        name="json-dump",
        category="json",
        effect="( val -- json_str:str )",
        summary="Serialize a Stak value to a compact JSON string.",
        details="Encodes maps, lists, primitives, and Records as compact JSON.",
        example='%{ "ok" #1 } %> <<',
        mnemonics=("jsondump", "tojson", "stringify", "jsondumps"),
    ),
    OperatorDoc(
        symbol="%>>",
        name="json-pretty",
        category="json",
        effect="( val -- json_str:str )",
        summary="Serialize a Stak value to a pretty-printed JSON string (2-space indent).",
        details="Encodes maps, lists, primitives, and Records with 2-space indentation.",
        example='%{ "ok" #1 "n" 42 } %>> <<',
        mnemonics=("jsonpretty", "prettyjson", "tojsonpretty"),
    ),
    # ── Regex (`/` Domain, 4) ────────────────────────────────────────────────
    OperatorDoc(
        symbol="/?",
        name="re-match",
        category="regex",
        effect="( str pattern:str -- bool )",
        summary="Test if regex `pattern` matches anywhere in `str`.",
        details="Runs `re.search(pattern, str)` and pushes `#1` on match or `#0` otherwise.",
        example='"err 404" \'\\d+\' /?   ;; => #1',
        mnemonics=("regex", "rematch", "research", "match"),
    ),
    OperatorDoc(
        symbol="/$",
        name="re-findall",
        category="regex",
        effect="( str pattern:str -- list )",
        summary="Find all regex matches in `str` (`re.findall`).",
        details="Returns a list of all matches; multi-group tuples are converted into Stak lists.",
        example='"a1 b22 c3" \'\\d+\' /$   ;; => { "1" "22" "3" }',
        mnemonics=("findall", "refindall", "regexfind"),
    ),
    OperatorDoc(
        symbol="/~",
        name="re-replace",
        category="regex",
        effect="( str pattern:str repl:str -- str )",
        summary="Replace all regex matches (`re.sub`).",
        details="Replaces every match of `pattern` in `str` with `repl` (supports backreferences).",
        example='"a1 b2" \'\\d+\' "X" /~   ;; => "aX bX"',
        mnemonics=("resub", "rereplace", "regexreplace"),
    ),
    OperatorDoc(
        symbol="/|",
        name="re-split",
        category="regex",
        effect="( str pattern:str -- list )",
        summary="Split `str` by regex pattern (`re.split`).",
        details="Splits `str` on every occurrence of regex `pattern` and returns a list of strings.",
        example='"a, b;  c" \'[,;]\\s*\' /|   ;; => { "a" "b" "c" }',
        mnemonics=("resplit", "regexsplit"),
    ),
    # ── Shell & Process (`!` Domain, 4) ──────────────────────────────────────
    OperatorDoc(
        symbol="!$",
        name="shell",
        category="shell",
        effect="( cmd:str -- stdout:str )",
        summary="Run shell command and return stdout (raises `StakIOError` on non-zero exit).",
        details="Executes `cmd` in the system shell, returns stdout with trailing newline stripped; non-zero exit raises `StakIOError`.",
        example='"uname -s" !$ <<',
        mnemonics=("shell", "sh", "exec", "run", "cmd", "system"),
    ),
    OperatorDoc(
        symbol="!$?",
        name="shell-status",
        category="shell",
        effect="( cmd:str -- map )",
        summary='Run shell command without throwing; returns `%{ "code" int "out" str "err" str }`.',
        details="Executes `cmd` and always returns a result map containing `code`, `out`, and `err`.",
        example='"git status --short" !$? :res\nres .code <<',
        mnemonics=("shellstatus", "shcheck", "runcmd", "subprocess"),
    ),
    OperatorDoc(
        symbol="!#",
        name="exit",
        category="shell",
        effect="( code:int -- )",
        summary="Exit process immediately with integer status `code`.",
        details="Calls `sys.exit(code)`.",
        example="1 !#",
        mnemonics=("exit", "quit", "sysexit"),
    ),
    OperatorDoc(
        symbol="!~",
        name="sleep",
        category="shell",
        effect="( secs:num -- )",
        summary="Sleep for `secs` seconds (`time.sleep`).",
        details="Suspends execution for the given integer or float number of seconds.",
        example="0.5 !~",
        mnemonics=("sleep", "wait", "delay", "pause"),
    ),
)

OPERATOR_DOCS: dict[str, OperatorDoc] = {doc.symbol: doc for doc in _OPERATORS}

# Verify catalog stays 100% synchronized with `tokens.ALL_OPERATORS` at import time.
_missing_ops = ALL_OPERATORS - OPERATOR_DOCS.keys()
_extra_ops = OPERATOR_DOCS.keys() - ALL_OPERATORS
if _missing_ops or _extra_ops:  # pragma: no cover
    raise RuntimeError(
        f"Operator docs catalog mismatch: missing={sorted(_missing_ops)}, extra={sorted(_extra_ops)}"
    )


IMPLICIT_DOCS: dict[str, ImplicitDoc] = {
    "_args": ImplicitDoc(
        name="_args",
        type_tag="list",
        summary="CLI arguments passed after the script filename.",
        details="List of strings corresponding to command-line arguments (`sys.argv[1:]`).",
        example='_args # 0 == [ "no args" << ] ?.',
    ),
    "_env": ImplicitDoc(
        name="_env",
        type_tag="map",
        summary="Snapshot of process environment variables.",
        details="Map from environment variable name to string value (`dict(os.environ)`).",
        example='_env "HOME" $ <<',
    ),
    "_cwd": ImplicitDoc(
        name="_cwd",
        type_tag="str",
        summary="Current working directory path.",
        details="String path returned by `os.getcwd()`.",
        example="_cwd <<",
    ),
    "_i": ImplicitDoc(
        name="_i",
        type_tag="int",
        summary="Current 0-based loop index.",
        details="Automatically bound inside `#:` (repeat), `!:` (each), `~:` (map), `?~` (filter), `/` (fold), and `//` (fold1).",
        example='5 [ "index={_i}" << ] #:',
    ),
    "_err": ImplicitDoc(
        name="_err",
        type_tag="map",
        summary="Caught error map inside a `!?` handler.",
        details='Contains keys `"kind"`, `"msg"`, `"file"`, `"line"`, and `"col"`. Only bound inside the handler quotation of `!?`.',
        example='[ 1 0 / ] [ _err .msg << ] !?',
    ),
    "_self": ImplicitDoc(
        name="_self",
        type_tag="quot",
        summary="Currently executing word or quotation (for anonymous recursion).",
        details="Pushes the active quotation/word reference so recursive lambdas can invoke `@_self` or `_self @`.",
        example="5 [ :n n 1 <= [ 1 ] [ n n 1 - @_self * ] ?: ] @",
    ),
    "_": ImplicitDoc(
        name="_",
        type_tag="any",
        summary="Wildcard discard placeholder.",
        details="Used in bindings (`:_`) and list destructuring (`:{ head _ *tail }`) to discard a value.",
        example="{ 1 2 3 } :{ first _ third }",
    ),
}


LITERAL_DOCS: dict[str, LiteralDoc] = {
    "#1": LiteralDoc(
        lexeme="#1",
        name="true",
        type_tag="bool",
        summary="Boolean `true` literal (`#1` is distinct from integer `1`).",
        mnemonics=("true", "booltrue", "yes"),
    ),
    "#0": LiteralDoc(
        lexeme="#0",
        name="false",
        type_tag="bool",
        summary="Boolean `false` literal (`#0` is distinct from integer `0`).",
        mnemonics=("false", "boolfalse", "no"),
    ),
    "#_": LiteralDoc(
        lexeme="#_",
        name="null",
        type_tag="null",
        summary="Null literal (`None` in Python; open slice bound in `$:`).",
        mnemonics=("null", "none", "nil"),
    ),
}


SIGIL_DOCS: dict[str, SigilDoc] = {
    ":": SigilDoc(
        sigil=":name",
        name="bind-immut",
        effect="( val -- )",
        summary="Pop TOS and bind to an immutable local (`:x`), discard (`:_`), or constant (`:CONST`).",
        details="No whitespace between `:` and the identifier. Immutable bindings cannot be reassigned with `:=` (shadowing with another `:x` is allowed).",
        example="42 :answer\n3.14159 :PI",
        mnemonics=("let", "const", "bind", "val"),
    ),
    "::": SigilDoc(
        sigil="::name",
        name="bind-mut",
        effect="( val -- )",
        summary="Pop TOS and bind to a mutable local variable (`::x`).",
        details="Creates a boxed mutable lexical cell that can be updated via `:=x` (including from inside closures).",
        example="0 ::count\ncount 1 + :=count",
        mnemonics=("var", "mut", "letmut"),
    ),
    ":=": SigilDoc(
        sigil=":=name",
        name="assign-mut",
        effect="( val -- )",
        summary="Pop TOS and reassign an existing mutable local declared with `::name`.",
        details="Raises `StakMutabilityError` if `name` was bound immutably with `:name`.",
        example="count 1 + :=count",
        mnemonics=("assign", "setvar", "reassign"),
    ),
    ":{": SigilDoc(
        sigil=":{ a b *rest }",
        name="destruct-list",
        effect="( list -- )",
        summary="Destructure a list into immutable locals (with optional `_` wildcards and trailing `*rest`).",
        details="Pops a list and binds each positional target. Raises `StakValueError` on length mismatch.",
        example="{ 1 2 3 4 } :{ head *tail }",
        mnemonics=("unpack", "destruct", "destructure"),
    ),
    ":%{": SigilDoc(
        sigil=":%{ k1 k2 }",
        name="destruct-map",
        effect="( map|rec -- )",
        summary="Destructure keys from a map or fields from a record into immutable locals.",
        details="Pops a map or record and binds each named key/field to a local of the same name.",
        example='%{ "host" "localhost" "port" 8080 } :%{ host port }',
        mnemonics=("destructmap", "unpackmap"),
    ),
    "&": SigilDoc(
        sigil="&Word",
        name="quote-ref",
        effect="( -- quot )",
        summary="Push a reference to a word/local/implicit without invoking it.",
        details="Useful for passing a named word as a callback or higher-order function argument.",
        example="{ 1 2 3 } &Double ~:",
        mnemonics=("ref", "fnref", "quoteref"),
    ),
    "@": SigilDoc(
        sigil="@name",
        name="invoke-ref",
        effect="( -- ... )",
        summary="Invoke a callable stored in a local/implicit or named word.",
        details="Shorthand for pushing `name` and immediately executing `@`.",
        example="[ 2 * ] :dbl\n5 @dbl   ;; => 10",
        mnemonics=("invoke", "callref"),
    ),
    "^": SigilDoc(
        sigil="^Record",
        name="record-new",
        effect="( f1 f2 ... -- Record )",
        summary="Construct an instance of a nominal Record defined with `^=`.",
        details="Pops one value per declared field in declaration order and pushes a new `StakRecord` instance.",
        example='{ "x" "y" } ^= Vec\n3 4 ^Vec :v',
        mnemonics=("new", "construct", "make"),
    ),
    "?": SigilDoc(
        sigil="?Record",
        name="record-is",
        effect="( val -- bool )",
        summary="Test whether TOS is an instance of `Record`.",
        details="Pushes `#1` if TOS is an instance of the nominal record type, else `#0`.",
        example="v ?Vec   ;; => #1",
        mnemonics=("isinstance", "is", "isrecord"),
    ),
    ".": SigilDoc(
        sigil=".field",
        name="attr-get",
        effect="( obj -- val )",
        summary="Get a map key, record field, or Python object attribute.",
        details="Reads key/field/attribute `field` from TOS. Raises `StakKeyError` if missing.",
        example="vec .x <<",
        mnemonics=("getattr", "field", "prop"),
    ),
    ".=": SigilDoc(
        sigil=".=field",
        name="attr-set-copy",
        effect="( obj val -- obj' )",
        summary="Return a new copy of a map or record with `field` updated (non-mutating).",
        details="Does not modify the original map or record.",
        example="vec 10 .=x :vec2",
        mnemonics=("with", "updatecopy", "setcopy"),
    ),
    ".!": SigilDoc(
        sigil=".!field",
        name="attr-set-mut",
        effect="( obj val -- )",
        summary="Mutate a map key, record field, or Python attribute in place.",
        details="Explicit mutation (`!`); modifies the target object in place and leaves nothing on the stack.",
        example="vec 10 .!x",
        mnemonics=("setattr", "mutfield", "setmut"),
    ),
    ".>": SigilDoc(
        sigil=".method>",
        name="py-method-0",
        effect="( py_obj -- res )",
        summary="Call a 0-argument Python method `obj.method()`.",
        details="Pops a Python object/module, invokes `.method()`, and pushes the return value.",
        example="DT .datetime .now> .isoformat> <<",
        mnemonics=("method", "pymethod"),
    ),
    ".>>": SigilDoc(
        sigil=".method>>",
        name="py-method-args",
        effect="( args:list py_obj -- res )",
        summary="Call a Python method with positional arguments `obj.method(*args)`.",
        details="Pops a Python object/module and a list of positional args, invokes `.method(*args)`, and pushes the result.",
        example='{ "." } PATHLIB .Path>> :cwd',
        mnemonics=("methodargs", "pymethodargs"),
    ),
    ".%>": SigilDoc(
        sigil=".method%>",
        name="py-method-kw",
        effect="( args:list kwargs:map py_obj -- res )",
        summary="Call a Python method with positional and keyword arguments `obj.method(*args, **kwargs)`.",
        details="Pops a Python object/module, a kwargs map, and an args list, invokes `.method(*args, **kwargs)`, and pushes the result.",
        example='{ obj } %{ "indent" 2 } JSON .dumps%> <<',
        mnemonics=("methodkw", "pymethodkw"),
    ),
}


def get_operator_doc(symbol: str) -> OperatorDoc | None:
    """Return documentation for a standalone operator symbol, or `None`."""
    return OPERATOR_DOCS.get(symbol)


def get_implicit_doc(name: str) -> ImplicitDoc | None:
    """Return documentation for a built-in implicit variable, or `None`."""
    return IMPLICIT_DOCS.get(name)


def get_literal_doc(lexeme: str) -> LiteralDoc | None:
    """Return documentation for a hash literal (`#1`, `#0`, `#_`), or `None`."""
    return LITERAL_DOCS.get(lexeme)


def get_sigil_doc(sigil_key: str) -> SigilDoc | None:
    """Return documentation for an attached sigil key."""
    return SIGIL_DOCS.get(sigil_key)


def format_operator_hover(doc: OperatorDoc) -> str:
    """Format an `OperatorDoc` as clean Markdown for LSP hover."""
    aliases = ", ".join(f"`{m}`" for m in doc.mnemonics[:5])
    lines = [
        f"### `{doc.symbol}` — **{doc.name}** *({doc.category})*",
        f"```stak\n{doc.effect}\n```",
        doc.summary,
    ]
    if doc.details and doc.details != doc.summary:
        lines.append("")
        lines.append(doc.details)
    if doc.example:
        lines.append("")
        lines.append(f"**Example:**\n```stak\n{doc.example}\n```")
    if aliases:
        lines.append("")
        lines.append(f"*Mnemonics:* {aliases}")
    return "\n".join(lines)


def format_implicit_hover(doc: ImplicitDoc) -> str:
    """Format an `ImplicitDoc` as clean Markdown for LSP hover."""
    return "\n".join(
        [
            f"### `{doc.name}` — *implicit variable* (`{doc.type_tag}`)",
            doc.summary,
            "",
            doc.details,
            "",
            f"**Example:**\n```stak\n{doc.example}\n```",
        ]
    )


def format_literal_hover(doc: LiteralDoc) -> str:
    """Format a `LiteralDoc` as clean Markdown for LSP hover."""
    return f"### `{doc.lexeme}` — **{doc.name}** (`{doc.type_tag}`)\n{doc.summary}"


def format_sigil_hover(doc: SigilDoc, *, label: str | None = None) -> str:
    """Format a `SigilDoc` as clean Markdown for LSP hover."""
    heading = label or doc.sigil
    return "\n".join(
        [
            f"### `{heading}` — **{doc.name}**",
            f"```stak\n{doc.effect}\n```",
            doc.summary,
            "",
            doc.details,
            "",
            f"**Example:**\n```stak\n{doc.example}\n```",
        ]
    )


def search_mnemonics(query: str) -> list[OperatorDoc]:
    """Search operators by symbol, name, or English mnemonic prefix/substring."""
    q = query.strip().lower()
    if not q:
        return list(_OPERATORS)

    exact: list[OperatorDoc] = []
    prefix: list[OperatorDoc] = []
    substring: list[OperatorDoc] = []

    for doc in _OPERATORS:
        terms = (doc.symbol.lower(), doc.name.lower(), *(m.lower() for m in doc.mnemonics))
        if any(t == q for t in terms):
            exact.append(doc)
        elif any(t.startswith(q) for t in terms):
            prefix.append(doc)
        elif any(q in t for t in terms):
            substring.append(doc)

    return [*exact, *prefix, *substring]


__all__ = [
    "IMPLICIT_DOCS",
    "ImplicitDoc",
    "LITERAL_DOCS",
    "LiteralDoc",
    "OPERATOR_DOCS",
    "OperatorDoc",
    "SIGIL_DOCS",
    "SigilDoc",
    "format_implicit_hover",
    "format_literal_hover",
    "format_operator_hover",
    "format_sigil_hover",
    "get_implicit_doc",
    "get_literal_doc",
    "get_operator_doc",
    "get_sigil_doc",
    "search_mnemonics",
]
