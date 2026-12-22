# 02 — Execution Semantics, Type System & Runtime Model

This document defines how **Stak v1.0** programs execute at runtime: the operand stack, lexical environments and closures, dynamic types, stack-effect contracts, records, mutability rules, module evaluation, and error handling.

---

## 1. The Operand Stack Execution Model

1. Every Stak program executes against a single **active operand stack** (`stack: list[Any]`), where the **rightmost element** is the **Top of Stack (TOS)**.
2. All expressions evaluate strictly **left-to-right**:
   - **Literals** (`42`, `"hi"`, `#1`, `[ ... ]`) push a value onto TOS.
   - **Operators & Words** pop their operands (rightmost argument in stack-effect notation is TOS, popped first!) and push zero or more results.
   - Example: `10 3 -` pushes `10`, pushes `3` (TOS = `3`), then `-` pops `b = 3`, pops `a = 10`, and pushes `a - b = 7`.
3. **Sub-Stacks (Isolated Evaluation Scopes):**
   Certain constructs temporarily swap the active operand stack to a fresh empty list `sub = []`, evaluate their body, restore the outer stack, and consume `sub`:
   - **List literal `{ expr ... }`**: runs body on `sub`, pushes `sub` (as a Python `list`) onto the outer stack.
   - **Map literal `%{ expr ... }`**: runs body on `sub`, asserts `len(sub) % 2 == 0` (else raises `StakValueError`), builds `{sub[0]: sub[1], sub[2]: sub[3], ...}`, and pushes the Python `dict` onto the outer stack.
   - **String interpolation `"{expr}"`**: runs `expr` on `sub`, asserts `len(sub) == 1` (else raises `StackContractError`), stringifies `sub[0]`, and splices it into the string.
   - **Collection combinators (`~:` map, `?~` filter)**: evaluate each element cleanly (see §3 of `03-operators-and-stdlib.md`).
4. **Stack Underflow:** Any attempt to pop from an empty stack raises `StackUnderflowError` with the exact Stak file, line, column, operator name, and current stack contents.
5. **Top-Level Program Exit:** Leaving items on the operand stack at the end of a `.sk` script is **allowed** (useful for REPL and quick scripts); in `stak run`, leftover stack items are not auto-printed, while `stak repl` displays the live stack after every line.

---

## 2. Lexical Scoping, Bindings & Closures

Stak uses **strict lexical scoping** with first-class closures, backed by Python's native lexical closures or explicit environment frames.

### 2.1 Binding Rules
| Form | Scope & Mutability | Rebinding Behavior |
|---|---|---|
| `:x` | New **immutable** local in current scope | Rebinding with `:=x` raises `StakMutabilityError`. Shadowing with another `:x` in an inner quotation is allowed; shadowing `:x` in the *same* block is allowed (creates a fresh binding from that point onward). |
| `::x` | New **mutable** local in current scope | May be updated in place via `:=x` (including from inside closures that capture `x`!). |
| `:=x` | Reassigns nearest enclosing **mutable** local `x` | Raises `StakNameError` if `x` is undefined, or `StakMutabilityError` if `x` was bound with `:x` or `:CONST`. |
| `:CONST` | Immutable constant in current module/block | Never reassignable (`:=CONST` is a `LexError`/`ParseError`). Top-level `:CONST` is exported from the module. |
| `:_` | Discard binding | Pops TOS and discards it (never binds a variable). |

### 2.2 Destructuring Bindings
- **List destructuring `:{ a b c }`:** Pops TOS (must be a `list`), checks exact length (`len == 3`), and binds immutable locals `a`, `b`, `c` (`_` skips a position).
  - With rest target `:{ head *tail }`: checks `len >= 1`, binds `head` to `xs[0]` and `tail` to `xs[1:]` (a new list).
  - Length mismatch raises `StakValueError`.
- **Map destructuring `:%{ host port }`:** Pops TOS (must be a `dict` or `Record`), extracts keys `"host"` and `"port"` (raising `StakKeyError` if missing), and binds immutable locals `host` and `port`.

### 2.3 Quotations as Closures
- Evaluating `[ ... ]` does **not** execute its body; it constructs a `StakQuotation` object capturing the **lexical environment** active at the point of creation.
- Calling a quotation (`@`, `@x`, combinators) creates a new child lexical scope linked to the captured environment—NOT the caller's locals—while sharing the **active operand stack**.
- Mutable locals (`::count`) captured by a quotation are stored in a mutable cell (`[val]`) so closures can read and mutate shared state (e.g., counters, accumulators):
  ```stak
  [ 0 ::n [ n 1 + .. :=n ] ] ( -- [q] ) =: MakeCounter
  MakeCounter :tick
  @tick <<   ;; 1
  @tick <<   ;; 2
  ```

### 2.4 Word Definitions & Early Return (`^!`)
- `[ body ] =: Word` defines a named word in the current scope. Top-level words are mutually recursive within the same module (word names in a module are pre-declared before top-level execution runs, or resolved through the module namespace!).
- **Early Return (`^!`):** Executing `^!` immediately unwinds out of the **nearest enclosing named `Word` definition** (preserving the current operand stack as the word's return values).
  - Using `^!` inside a quotation passed to `?:`, `@:`, `#:`, or `!:` inside a word returns from that enclosing named word!
  - Using `^!` at top-level (outside any named word) raises `StakRuntimeError`.
- **`_self` Implicit Binding:** Inside any named word or quotation, `_self` refers to the currently executing `StakQuotation` / word, enabling anonymous recursion (`[ .. 1 <= [ ., 1 ] [ .. 1 - @_self * ] ?: ]`).

---

## 3. Dynamic Strong Type System

Stak is **dynamically and strongly typed**: every value carries a runtime type tag, and implicit cross-type coercions (such as `"5" + 1`) are **forbidden**—use explicit conversion ops (`>i`, `>f`, `>s`, `>b`, `>l`, `>m`).

### 3.1 Built-In Runtime Types

| Stak Type Tag (`??t`) | Python 3 Representation | Notes |
|---|---|---|
| `"int"` | `int` (excluding `bool`) | Arbitrary-precision integers (note: in Python `isinstance(True, int)` is `True`; Stak runtime MUST check `bool` before `int`!). |
| `"float"` | `float` | IEEE 754 double-precision floats. `int` + `float` promotes to `float`. |
| `"str"` | `str` | Immutable UTF-8 strings. |
| `"bool"` | `bool` | `#1` (`True`) and `#0` (`False`). Strict boolean—never treated as `int` in arithmetic! |
| `"null"` | `NoneType` | `#_` (`None`). |
| `"list"` | `list` | Plain Python `list` for zero-copy Python FFI. |
| `"map"` | `dict` | Plain Python `dict` for zero-copy Python FFI. |
| `"quot"` | `StakQuotation` | First-class closure / word reference with optional contract metadata. |
| `"rec:<Name>"` | `StakRecord` subclass | Lightweight named record instance (see §5). |
| `"py"` | Any other Python object | Imported modules, class instances, functions, file handles, etc. |

### 3.2 Truthiness Rules
Conditionals (`?:`, `?.`, `?!`, `@:`, `?~`, `&&`, `||`, `!`, `>b`) evaluate truthiness strictly as:
- **Falsy (`#0`):** `#0` (`False`), `#_` (`None`), `0`, `0.0`, `""`, `{}` (empty list), `%{}` (empty map).
- **Truthy (`#1`):** Everything else (non-zero numbers, non-empty strings/lists/maps, all quotations, all records, truthy Python objects).

### 3.3 Numeric Promotion & Strict Booleans
- Arithmetic (`+`, `-`, `*`, `/`, `//`, `%`, `**`) accepts `int` and `float` (mixing `int` and `float` yields `float`; `/` always yields `float`; `//` yields `int` for `int // int` and `float` otherwise).
- **Strict Boolean Guard:** Passing `#1` or `#0` to numeric arithmetic (`#1 1 +`) raises `StakTypeError`! (Python allows `True + 1 == 2`, so Stak's runtime explicitly rejects `bool` in numeric operations.)
- **Equality (`==`, `!=`):** Value equality across Stak types, EXCEPT `#1 == 1` is `#0` (false) and `#0 == 0` is `#0` (false). `1 == 1.0` is `#1` (true).

---

## 4. Optional Stack-Effect Contracts

Stack-effect contracts `( in1 in2 -- out1 )` are a first-class safety feature in Stak. They document stack behavior and are **checked automatically at runtime** (enabled by default; can be disabled in release mode via `stak run --no-contracts` for maximum speed).

### 4.1 What Gets Checked
Given a contract `( i_1 ... i_m -- o_1 ... o_n )` attached to a word or quotation:
1. **Entry check (before body runs):**
   - If the input side has no variadic `*slot`:
     - Verify `len(stack) >= m` (else raise `StackContractError: expected at least m items on stack`).
     - For each input slot with a `:type` annotation, verify the corresponding stack item matches `type` (e.g., `int`, `float`, `num` (`int|float`), `str`, `bool`, `null`, `list`, `map`, `quot`, `any`, or a `Record` name like `Vec`).
   - Record `depth_before = len(stack)`.
2. **Exit check (after body returns normally, including via `^!`):**
   - If neither input nor output side contains a variadic `*slot`:
     - Expected exit depth is `depth_before - m + n`.
     - Verify `len(stack) == depth_before - m + n` (else raise `StackContractError` showing expected vs. actual depth delta and current stack snapshot!).
   - For each output slot with a `:type` annotation, verify the top `n` items match their declared types.
3. **Variadic (`*`) contracts:** e.g. `( *a [q] -- *b )` still checks non-variadic typed slots at the top of the stack (e.g., `[q]` is a `quot`) while waiving exact net depth enforcement.

### 4.2 Contract Examples
```stak
;; Untyped depth contract: must consume 2 items, leave 1 item
[ + 2 / ] ( a b -- avg ) =: Avg

;; Typed contract: enforces int input and int output
[ .. * ] ( n:int -- sq:int ) =: Square

;; Record-typed contract
[ .. .x >< .y + ] ( v:Vec -- total:num ) =: Manhattan
```

---

## 5. Lightweight Named Records (Structs)

Records give scripts clean structured data without verbose boilerplate:

```stak
{ "x" "y" } ^= Vec
3 4 ^Vec :v         ;; constructs Vec(x=3, y=4)
v .x <<             ;; 3
v 10 .=x :v2        ;; non-mutating copy: Vec(x=10, y=4); v.x is still 3
v 99 .!y            ;; mutates v.y in place to 99
v ?Vec <<           ;; #1
42 ?Vec <<          ;; #0
```

### Record Semantics
1. **Declaration:** `{ "f1" "f2" ... } ^= Name` creates a `StakRecord` type named `Name` with ordered fields `("f1", "f2", ...)`. Duplicate or non-identifier field names raise `StakValueError`.
2. **Construction (`^Name`):** Pops `len(fields)` items from the stack (first field deepest, last field on TOS) and pushes a `Name` instance.
3. **Field Access:**
   - `.f` reads field `f` (raises `StakKeyError` if `Name` has no field `f`).
   - `.=f` pops `val` and `rec`, returns a **shallow copy** of `rec` with `f = val`.
   - `.!f` pops `val` and `rec`, mutates `rec.f = val` in place.
4. **Value Equality & Stringification:** Two instances of the same record type are `==` iff all field values are `==`. Stringifying (`>s`) renders `^Vec{x=3, y=4}`.
5. **Map Interop:** `>m` converts a record to a plain Python `dict` (`{"x": 3, "y": 4}`), and `:%{ x y }` destructures record fields just like map keys.

---

## 6. Mutability & Copy Semantics

Stak balances **safe functional pipelines** with **zero-copy Python interop**:

1. **Underlying Storage:** Stak lists and maps are real Python `list` and `dict` objects—no conversion layer is needed when passing them into Python FFI libraries.
2. **Default Non-Mutating Operators:** Pipeline operators (`+`, `-`, `*`, `<+`, `+>`, `~:`, `?~`, `^<`, `^>`, `.=field`) always return a **new shallow copy**, leaving the original list/map/record untouched.
3. **Explicit Mutating Digraphs:** All in-place mutations are visually marked with `!`:
   - `!<+` (append in place), `!<-` (pop last in place), `!:=` (set index/key in place), `!-` (delete index/key in place), `.!field` (set field/attr in place), and `:=x` (reassign mutable local).
4. **Explicit Deep Copy:** When needed, Python's `copy` module is one line away via FFI (`"copy" =% COPY`), or shallow-copying via `>l` / `>m`.

---

## 7. Modules & Import Semantics

### 7.1 Local Stak Modules (`"./path.sk" => MOD`)
1. Paths are resolved relative to the **importing file's directory** (or via `STAK_PATH` search directories if not starting with `./` or `../`).
2. Each module is evaluated **once** and cached by its canonical absolute path (preventing duplicate execution; circular imports raise `StakImportError`).
3. A module exports all **top-level**:
   - Defined words (`=: Word`)
   - Record types (`^= Rec`)
   - Constants (`:CONST`)
   - *(Top-level `IDENT_LOCAL` and `IDENT_IMPLICIT` variables are private to the module.)*
4. Callers access exports via qualified tokens: `MOD.Word`, `MOD.CONST`, `MOD.&Word`, `MOD.^Rec`, `MOD.?Rec`.

### 7.2 Python 3 Modules (`"pkg.mod" =% MOD`)
1. Invokes Python's `importlib.import_module("pkg.mod")` and binds the resulting Python module object to `IDENT_CONST` `MOD`.
2. Members are accessed via standard postfix attribute/method sigils:
   - `MOD .attr` — read attribute/constant (e.g., `MATH .pi`)
   - `MOD .fn>` — call 0-arg function `MOD.fn()`
   - `{ arg1 arg2 } MOD .fn>>` — call `MOD.fn(arg1, arg2)`
   - `{ arg1 } %{ "k" v } MOD .fn%>` — call `MOD.fn(arg1, k=v)`

---

## 8. Error Model & Diagnostics

### 8.1 Exception Hierarchy
All Stak errors inherit from `StakError` and carry source location (`file`, `line`, `col`), human-readable message, error `kind`, and a snapshot of the operand stack:

| Error Kind | When Raised |
|---|---|
| `LexError` | Non-ASCII code byte, unterminated string/comment, invalid token, bare `,` |
| `ParseError` | Unmatched bracket, malformed contract, invalid definition target |
| `StackUnderflowError` | Operator/word attempted to pop more items than exist on stack |
| `StackContractError` | Stack-effect contract depth or type check failed on entry/exit |
| `StakTypeError` | Invalid operand type (e.g. `#1 1 +`, `"a" 2 -`) |
| `StakValueError` | Invalid value (division by zero, odd map literal count, bad destructuring length, bad `>i` parse) |
| `StakKeyError` | Missing map key, index out of range, or unknown record/Python attribute |
| `StakNameError` | Reference to undefined local, word, constant, or module export |
| `StakMutabilityError` | Reassigning immutable `:x` or `:CONST` |
| `StakIOError` | File read/write/delete failure, shell command non-zero exit (`!$`) |
| `StakImportError` | Missing module or circular import |
| `StakUserError` | Raised explicitly by user code via `"message" !!` |

### 8.2 Catching Errors (`!?`) & Raising (`!!`)
- `"something broke" !!` raises `StakUserError` with `msg = "something broke"`.
- `[ risky_code ] [ handler_code ] !?`:
  1. Snapshots the operand stack length `saved_depth` before entering `[ risky_code ]`.
  2. If `[ risky_code ]` succeeds, `[ handler_code ]` is skipped.
  3. If any `StakError` (or Python `Exception` from FFI) is raised inside `[ risky_code ]`:
     - Truncates any partial garbage pushed above `saved_depth` back to `saved_depth` (if deeper).
     - Runs `[ handler_code ]` with implicit local `_err` bound to a Stak map:
       `%{ "kind" "StakValueError" "msg" "division by zero" "file" "app.sk" "line" 14 "col" 8 }`.

### 8.3 Plain-English Diagnostic Format
Even though Stak source code is cryptic, **every error message must be crystal clear**:
```text
[StakTypeError] app.sk:14:9
  14 | { 1 2 3 } "x" +
     |               ^
  Cannot apply '+' to <list> and <str>.
  Hint: Use '>s' to convert values to string, or '{ "x" } +' to append a list.
  Stack (top last, depth 2):
    [0] list : [1, 2, 3]
    [1] str  : 'x'
  Trace:
    at Process (app.sk:14:9)
    at <module> (app.sk:22:1)
```
