# 04 — Python 3 Transpiler Architecture & Implementation Blueprint

This document is the engineering blueprint for implementing **Stak v1.0** in **Python 3.11+**, transpiling `.sk` source code directly to Python 3.11+ and executing it with source-mapped diagnostics, a CLI, and an interactive REPL.

---

## 1. Recommended Project Layout

```text
stak/
├── pyproject.toml              # Package metadata & console script: stak = stak.cli:main
├── src/
│   └── stak/
│       ├── __init__.py
│       ├── errors.py           # StakError hierarchy & plain-English diagnostic formatter
│       ├── tokens.py           # TokenType enum, Token dataclass (kind, lexeme, line, col)
│       ├── lexer.py            # Maximal-munch ASCII lexer + string interpolation sub-lexing
│       ├── ast_nodes.py        # Frozen dataclasses for every AST node with Span(file, line, col)
│       ├── parser.py           # Recursive-descent postfix parser (quotations, literals, contracts, defs)
│       ├── codegen.py          # AST -> Python 3 source generator + line source-map table
│       ├── runtime.py          # StakVM/Context, StakQuotation, StakRecord, built-in ops & stdlib
│       ├── loader.py           # Module cache, relative/STAK_PATH resolution, cycle detection
│       ├── repl.py             # Interactive REPL with live stack preview & multiline bracket tracking
│       └── cli.py              # `stak run`, `stak build`, `stak check`, `stak repl`, `stak fmt-ast`
└── tests/
    ├── test_lexer.py
    ├── test_parser.py
    ├── test_runtime_ops.py
    ├── test_contracts.py
    ├── test_records_modules.py
    ├── test_python_ffi.py
    └── fixtures/               # End-to-end .sk programs with expected stdout/stderr
```

---

## 2. Compilation & Execution Pipeline

```text
  .sk Source File
        │
        ▼
  ┌───────────┐   Maximal-munch 7-bit ASCII scan, casing classification,
  │   Lexer   │   attached sigil vs. standalone op disambiguation
  └─────┬─────┘
        │ list[Token]
        ▼
  ┌───────────┐   Groups [ ], { }, %{ }, ( -- ), :{ }, :%{ },
  │  Parser   │   recognizes postfix defs (=:, ^=, =>, =%)
  └─────┬─────┘
        │ Program AST
        ▼
  ┌───────────┐   Emits clean Python 3 code calling `stak.runtime` helpers,
  │  Codegen  │   records py_line -> (sk_file, sk_line, sk_col) source map
  └─────┬─────┘
        │ Python 3 source + SourceMap
        ▼
  ┌───────────┐   `stak run`: compile() & exec() in-process with StakContext
  │  Runtime  │   `stak build`: write standalone .py file
  └───────────┘
```

---

## 3. Stage 1 — Lexer Design (`lexer.py`)

### 3.1 Core Algorithm
Maintain `(src, pos, line, col, file)`. Loop until `pos >= len(src)`:
1. Skip ASCII whitespace (`' '`, `'\t'`, `'\r'`, `'\n'`), updating `line`/`col`.
2. **ASCII Guard:** If `ord(ch) > 127`, raise `LexError("Non-ASCII character in code position...")`.
3. **Comments:**
   - `;;` → consume until `\n` or EOF.
   - `;[` → track `depth = 1`; increment on `;[`, decrement on `;]`, raise `LexError` on EOF before `depth == 0`.
4. **Strings:**
   - `"""` / `"` → interpolated string token (`STRING_INTERP`, storing a list of `LiteralChunk(str) | ExprChunk(list[Token])`). When encountering unescaped `{`, recursively invoke a sub-lexer until matching `}` (tracking nested `{` and nested strings!).
   - `'''` / `'` → raw string token (`STRING_RAW`).
5. **Numbers:**
   - `[0-9]` or (`-` followed immediately by `[0-9]`): scan hex `0x`, bin `0b`, oct `0o`, decimal int, or float/scientific notation. Validate underscore rules.
6. **Hash Literals (`#1`, `#0`, `#_`):**
   - Check `#1`, `#0`, `#_` *before* standalone `#` / `#?` / `#:` (ensure `#1` is not followed by `[a-zA-Z0-9_]`).
7. **Attached Sigils (Whitespace-Sensitive Check):**
   - Peek ahead **without skipping whitespace**:
     - `:{` → `DESTRUCT_LIST_OPEN`; `:%{` → `DESTRUCT_MAP_OPEN`.
     - `::` + `[a-z_]` ident → `BIND_MUT`
     - `:=` + `[a-z_]` ident → `ASSIGN_MUT`
     - `:` + `[a-z_]` ident → `BIND_IMMUT`
     - `:` + `[A-Z][A-Z0-9_]*` (all caps) → `BIND_CONST`
     - `&` + ident → `QUOTE_REF`
     - `@` + ident → `INVOKE_REF`
     - `.=` + ident → `ATTR_SET`; `.!` + ident → `ATTR_MUT`
     - `.` + ident + (`%>` | `>>` | `>`) → `METHOD_CALLKW` / `METHOD_CALLN` / `METHOD_CALL0`
     - `.` + ident → `ATTR_GET`
     - `^` + `IDENT_WORD` → `REC_NEW`
     - `?` + `IDENT_WORD` → `REC_IS`
8. **Identifiers & Qualified Module Access:**
   - Scan `[a-zA-Z_][a-zA-Z0-9_]*` and classify via regex into `IDENT_LOCAL`, `IDENT_WORD`, `IDENT_CONST`, or `IDENT_IMPLICIT`.
   - **If `IDENT_CONST` is immediately followed by `.`** (no whitespace):
     - `.&` + `IDENT_WORD` → `QUAL_REF(mod, word)`
     - `.^` + `IDENT_WORD` → `QUAL_REC_NEW(mod, rec)`
     - `.?` + `IDENT_WORD` → `QUAL_REC_IS(mod, rec)`
     - `.` + `IDENT_WORD` → `QUAL_WORD(mod, word)`
     - `.` + `IDENT_CONST` → `QUAL_CONST(mod, const)`
9. **Delimiters & Maximal-Munch Operators:**
   - `[`, `]`, `{`, `}`, `%{`, `(`, `)`, `--` (inside contracts).
   - Match against the sorted-by-length-descending operator table (3-char ops like `!<+`, `!<-`, `!:=`, `!$?`, `..>`, `..=`, `..2`, `.,2`, `??t`, `?>p`, `@%>`, `%>>`, `$>>` checked before 2-char ops, before 1-char ops!).
10. **Helpful Errors for Common Traps:**
    - Bare `,` → hint about whitespace separation vs. `.,` / `,.`.
    - Bare `:` followed by space → hint that `:name` must have no space.
    - Bare `;` → hint about `;;` line comments and `;[ ... ;]` block comments.

---

## 4. Stage 2 — AST & Parser Design (`ast_nodes.py`, `parser.py`)

Because Stak is postfix, the parser is remarkably compact (~250 lines of Python) with **zero operator precedence climbing**!

### 4.1 Core AST Nodes (all carry `span: Span`)
- `Program(items: list[Node])`
- `Literal(value: int | float | bool | None | str)`
- `InterpString(parts: list[str | list[Node]])`
- `Quotation(body: list[Node], contract: Contract | None)`
- `ListLit(items: list[Node])`
- `MapLit(items: list[Node])`
- `Contract(inputs: list[Slot], outputs: list[Slot])` where `Slot(name, type_tag, variadic)`
- `WordDef(name: str, body: list[Node], contract: Contract | None)`
- `RecordDef(name: str, fields: tuple[str, ...])`
- `ImportStak(path: str, alias: str)`
- `ImportPy(module: str, alias: str)`
- `Bind(name: str, mode: Literal["immut", "mut", "assign", "const"])`
- `DestructList(targets: list[str], rest: str | None)`
- `DestructMap(keys: list[str])`
- `VarRef(name: str, kind: Literal["local", "const", "implicit"])`
- `WordCall(name: str)`
- `QuoteRef(name: str, kind: str)`
- `InvokeRef(name: str)`
- `AttrOp(name: str, mode: Literal["get", "set", "mut"])`
- `MethodCall(name: str, arity: Literal["0", "n", "kw"])`
- `RecordOp(name: str, mode: Literal["new", "is"])`
- `QualOp(mod: str, member: str, mode: Literal["word", "const", "ref", "rec_new", "rec_is"])`
- `Op(symbol: str)`

### 4.2 Postfix Definition Lookahead
In `parse_item()`:
1. Parse an expression `node = parse_expr()`.
2. If `node` is `Quotation` and next token is `=:`: consume `=:` and `IDENT_WORD`, return `WordDef`.
3. If `node` is `ListLit` and next token is `^=`: consume `^=` and `IDENT_WORD`, verify all items in `node.items` are plain `Literal(str)` matching `[a-zA-Z_][a-zA-Z0-9_]*`, return `RecordDef`.
4. If `node` is plain `Literal(str)` and next token is `=>` or `=%`: consume operator and `IDENT_CONST`, return `ImportStak` or `ImportPy`.
5. Otherwise return `node`.

---

## 5. Stage 3 — Code Generation to Python 3 (`codegen.py`)

### 5.1 Execution Strategy: Python Functions + Explicit Lexical Cells
To keep generated Python readable, fast, and 100% faithful to Stak's lexical scoping & closures:
- Every module compiles to a Python function `def _stak_module(_ctx):` receiving a `StakContext`.
- **Active Operand Stack:** `_s = _ctx.stack` (a plain Python `list`).
- **Lexical Environment:** Each scope uses Python's own local variables (`_v_x`), with **mutable locals** (`::x`) boxed in a 1-element list `_m_x = [_pop()]` so nested Python `def` closures can read (`_m_x[0]`) and mutate (`_m_x[0] = _pop()`) without Python's `nonlocal` rebinding quirks!
- **Shadowing:** Because Stak allows `:x` to shadow an earlier `:x` in the same block, the codegen maintains a compile-time scope table mapping Stak name `x` → unique Python identifier `_v_x_1`, `_v_x_2`, etc.!
- **Named Word Pre-Declaration:** Before emitting top-level items in a module, the codegen scans top-level `WordDef` names so mutually recursive words resolve through `_mod_words["Word"]`.
- **Early Return (`^!`):** Compiles to `raise _StakReturn()` inside words; every `WordDef` wrapper catches `_StakReturn` and still runs the exit stack-effect contract check before returning!

### 5.2 Codegen Translation Table

| Stak Construct | Emitted Python 3 Code |
|---|---|
| `42` | `_ctx.push(42)` |
| `x` (immut local) | `_ctx.push(_v_x_1)` |
| `x` (mut local) | `_ctx.push(_m_x_1[0])` |
| `:x` | `_v_x_1 = _ctx.pop(loc)` |
| `::x` | `_m_x_1 = [_ctx.pop(loc)]` |
| `:=x` | `_m_x_1[0] = _ctx.pop(loc)` |
| `{ a b }` | `_ctx.push(_eval_list(_ctx, lambda _ctx: (...)))` |
| `%{ "k" 1 }` | `_ctx.push(_eval_map(_ctx, lambda _ctx: (...)))` |
| `[ body ] ( a -- b )` | `def _q_7(_ctx, _self): ...` wrapped in `StakQuotation(_q_7, contract=...)` |
| `+` | `_op_add(_ctx, loc)` |
| `?:` | `_comb_ifelse(_ctx, loc)` |
| `Foo` | `_call_word(_ctx, _mod_words["Foo"], loc)` |
| `obj .name` | `_attr_get(_ctx, "name", loc)` |
| `{ a } obj .fn>>` | `_method_call_n(_ctx, "fn", loc)` |
| `"json" =% JSON` | `_c_JSON = _ctx.import_py("json", loc)` |
| `"./u.sk" => U` | `_c_U = _ctx.import_stak("./u.sk", __stak_file__, loc)` |

### 5.3 Source Mapping & Tracebacks
- Every emitted Python statement that can fail passes a compact integer site ID `loc` indexing into a module-level `__STAK_LOCS__ = [(line, col, source_snippet), ...]` table (or embeds `(__file__, line, col)`).
- Whenever a `StakError` or unhandled Python exception occurs inside FFI/runtime:
  1. `runtime.py` records a lightweight **Stak call frame stack** (`_ctx.call_stack.append((word_name, file, line, col))`) on every word/quotation entry and pops on exit (`try/finally`).
  2. The diagnostic formatter reads the exact line from the `.sk` source file, draws the `^` caret under `col`, prints the error message + optional hint, formats the top 10 stack items with types, and prints the Stak call trace—never exposing raw Python stack frames unless `--debug-py` is passed!

---

## 6. Stage 4 — Runtime Core (`runtime.py`)

### 6.1 Key Runtime Classes
- **`StakContext`**:
  - `stack: list[Any]` — active operand stack
  - `call_stack: list[CallFrame]` — for tracebacks
  - `check_contracts: bool = True`
  - `implicit_stack: list[dict[str, Any]]` — scoped bindings for `_i`, `_err`, `_self`
  - `loader: ModuleLoader` — cached `.sk` module loader
  - `push(v)`, `pop(loc)`, `pop_n(n, loc)`, `peek(loc)`, `with_substack(fn)`
- **`StakQuotation`**:
  - Holds `fn`, `name` (`"<quot>"` or `"WordName"`), `contract: ContractSpec | None`, `is_word: bool`.
  - `invoke(ctx, loc)`: runs contract entry check → pushes call frame → executes `fn(ctx, self)` (catching `_StakReturn` if `is_word`) → runs contract exit check → pops call frame.
  - `__call__(self, *args)`: Python FFI callback adapter (creates a temporary `StakContext` initialized with `list(args)` and returns `None` / `stack[0]` / `tuple(stack)`).
- **`StakRecordType` & `StakRecord`**:
  - `StakRecordType(name: str, fields: tuple[str, ...])`
  - `StakRecord` stores `_type` and `_values: dict[str, Any]`, implements `__eq__`, `__repr__` (`^Vec{x=3, y=4}`), `copy_with(field, val)`, and `to_dict()`.
- **Strict Type Guards:**
  - `is_stak_int(v)`: `type(v) is int` (rejects `bool`!)
  - `is_stak_num(v)`: `type(v) is int or type(v) is float`
  - `stak_eq(a, b)`: if `isinstance(a, bool) != isinstance(b, bool)` return `False`; else recursive equality (so `[True] == [1]` is also `False`!).

---

## 7. CLI & REPL Design (`cli.py`, `repl.py`)

### 7.1 CLI Subcommands
| Command | Behavior |
|---|---|
| `stak run <file.sk> [-- args...]` | Lex, parse, transpile in memory, execute with `_args = args` |
| `stak run --no-contracts <file.sk>` | Disable runtime stack-effect contract checks for maximum throughput |
| `stak run --debug-py <file.sk>` | Also print raw Python traceback on unhandled FFI exceptions |
| `stak build <file.sk> [-o out.py]` | Emit readable Python 3 source file |
| `stak check <file.sk>` | Lex & parse only; report syntax/scoping errors without executing |
| `stak repl` | Launch interactive Stak REPL |

### 7.2 Interactive REPL (`stak repl`)
- Persists operand stack, top-level words, constants, records, and locals across lines.
- Automatically detects unclosed `[`, `{`, `%{`, `(` and switches prompt from `sk> ` to `... ` for multiline entry.
- After each evaluated input, prints the live stack compactly:
  ```text
  sk> 10 20 +
  stack [1]: 30
  sk> .. *
  stack [1]: 900
  ```
- Built-in REPL meta-commands (prefixed with `\` so they never collide with Stak tokens):
  - `\s` — print full stack with type tags
  - `\c` — clear operand stack
  - `\w` — list defined words, records, and constants
  - `\p <expr>` — show transpiled Python code for `<expr>`
  - `\q` — quit REPL

---

## 8. Incremental Implementation Roadmap & Test Strategy

Build and test Stak in **6 clean vertical milestones**:

1. **Milestone 1 — Lexer & Token Tests:** Implement `errors.py`, `tokens.py`, `lexer.py`. Test all ASCII digraphs, maximal-munch priority, non-ASCII rejection, comments, casing classes, attached sigils vs. spaced ops, and nested string interpolation.
2. **Milestone 2 — Parser & AST Tests:** Implement `ast_nodes.py`, `parser.py`. Test nested quotations, list/map literals, stack-effect contracts, destructuring, and postfix definitions (`=:`, `^=`, `=>`, `=%`).
3. **Milestone 3 — Core Runtime & Codegen:** Implement `runtime.py` and `codegen.py` for literals, stack ops, polymorphic arithmetic, lexical locals/closures, control-flow combinators, and console I/O. Verify FizzBuzz and Factorial end-to-end!
4. **Milestone 4 — Contracts, Records, Collections & Stdlib:** Add runtime contract checker, `StakRecord`, explicit mutating ops, filesystem (`$`), JSON (`%`), regex (`/`), shell (`!`), and `!?` error handling with source-mapped diagnostics.
5. **Milestone 5 — Module Loader & Python 3 FFI:** Implement `loader.py` (`=>`), Python imports (`=%`), `.name>`/`.name>>`/`.name%>`, `@>`/`@%>`, and `StakQuotation.__call__` callbacks.
6. **Milestone 6 — CLI, REPL & Cookbook Verification:** Implement `cli.py` and `repl.py`, run every example in `docs/05-examples-and-cookbook.md` as an automated pytest integration fixture!
