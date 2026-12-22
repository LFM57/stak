# 03 — Complete Operators, Combinators, Standard Library & Python FFI

This document is the authoritative behavioral reference for every built-in operator, combinator, standard library primitive, implicit variable, and Python 3 FFI mechanism in **Stak v1.0**.

> **Stack-Effect Notation:** `( a b -- c )` means `b` is on **Top of Stack (TOS)** and `a` is immediately below `b`. After execution, both are consumed and `c` is on TOS.

---

## 1. Stack Manipulation Operators

| Op | Mnemonic | Effect | Behavior |
|---|---|---|---|
| `..` | dup | `( a -- a a )` | Duplicate TOS |
| `..2` | 2dup | `( a b -- a b a b )` | Duplicate top two items preserving order |
| `.,` | drop | `( a -- )` | Discard TOS |
| `.,2` | 2drop | `( a b -- )` | Discard top two items |
| `><` | swap | `( a b -- b a )` | Swap top two items |
| `.^` | over | `( a b -- a b a )` | Copy second item onto TOS |
| `~>` | rot | `( a b c -- b c a )` | Rotate top three items left (3rd moves to TOS) |
| `<~` | unrot | `( a b c -- c a b )` | Rotate top three items right (TOS moves to 3rd) |
| `,.` | nip | `( a b -- b )` | Discard second item, keeping TOS |
| `<>` | tuck | `( a b -- b a b )` | Copy TOS underneath second item |
| `#?` | depth | `( -- int )` | Push current operand stack depth |

---

## 2. Arithmetic & Polymorphic Operators (Contextual Rule #3)

These core operators adapt cleanly to operand types while rejecting nonsensical combinations with `StakTypeError`:

### 2.1 `+` (Add / Concatenate / Merge)
| Operands `( a b -- res )` | Result |
|---|---|
| `num num` | Numeric sum (`int` or `float`) |
| `str str` | String concatenation |
| `list list` | New concatenated list (`a + b`, non-mutating) |
| `map map` | New merged map (`{**a, **b}`, right keys win, non-mutating) |

### 2.2 `-` (Subtract / Remove)
| Operands `( a b -- res )` | Result |
|---|---|
| `num num` | Numeric difference (`a - b`) |
| `str str` | New string with all occurrences of substring `b` removed |
| `list list` | New list containing elements of `a` not in `b` (order preserved) |
| `map key` | New map equal to `a` with key `b` removed if present |

### 2.3 `*` (Multiply / Repeat)
| Operands `( a b -- res )` | Result |
|---|---|
| `num num` | Numeric product (`a * b`) |
| `str int` | String repeated `b` times (`max(b, 0)`) |
| `list int` | New list repeated `b` times |

### 2.4 `/` (Divide / Split / Chunk / Fold)
| Operands | Result |
|---|---|
| `( num num -- float )` | Floating-point division (`b == 0` raises `StakValueError`) |
| `( str str -- list )` | Split string `a` by delimiter `b` (if `b == ""`, split into characters) |
| `( list int -- list )` | Split list `a` into chunks of size `b` (`b <= 0` raises `StakValueError`) |
| `( seq init [fn] -- acc )` | **Fold / Reduce:** starts with `acc = init`; for each `item` in `seq`, pushes `acc` then `item`, runs `[fn]` (must leave 1 new `acc` on stack, with `_i` bound to index). |

### 2.5 `//` (Floor Division / Fold1)
| Operands | Result |
|---|---|
| `( num num -- num )` | Floor division (`a // b`; `b == 0` raises `StakValueError`) |
| `( seq [fn] -- acc )` | **Fold1 (no initial value):** uses `seq[0]` as initial `acc` and folds remaining items (empty `seq` raises `StakValueError`). |

### 2.6 `%`, `**`, `~-`
| Op | Operands | Result |
|---|---|---|
| `%` | `( num num -- num )` | Modulo (`a % b`; `b == 0` raises `StakValueError`) |
| `**` | `( num num -- num )` | Exponentiation (`a ** b`) |
| `~-` | `( num -- num )` | Unary arithmetic negation (`-a`) |
| `~-` | `( str -- str )` | Reverse string (`a[::-1]`) |
| `~-` | `( list -- list )` | New reversed list (`list(reversed(a))`) |

---

## 3. Comparison, Logic & Membership

| Op | Effect | Behavior |
|---|---|---|
| `==` | `( a b -- bool )` | Value equality (strict: `#1 == 1` is `#0`, `1 == 1.0` is `#1`) |
| `!=` | `( a b -- bool )` | Value inequality |
| `<` | `( a b -- bool )` | Less than (numbers or strings; mixed types raise `StakTypeError`) |
| `<=` | `( a b -- bool )` | Less than or equal |
| `>` | `( a b -- bool )` | Greater than |
| `>=` | `( a b -- bool )` | Greater than or equal |
| `!` | `( a -- bool )` | Logical NOT of truthiness (`#1` if falsy, `#0` if truthy) |
| `&&` | `( a b -- bool )` | Strict logical AND on values; if **both** `a` and `b` are quotations `[q1] [q2] &&`, executes `[q1]` first and short-circuits (skips `[q2]`) if falsy! |
| `\|\|` | `( a b -- bool )` | Strict logical OR on values; if **both** `a` and `b` are quotations `[q1] [q2] \|\|`, executes `[q1]` first and short-circuits if truthy! |
| `??` | `( a b -- a\|b )` | Null coalescing: returns `b` iff `a` is `#_` (null), otherwise `a` (keeps `#0`, `0`, `""`) |
| `~=` | `( val seq -- bool )` | Membership test: substring in `str`, item in `list`, key in `map` |

---

## 4. Control Flow & Higher-Order Combinators

All control flow in Stak uses quotations `[ ... ]` and pure ASCII digraphs—zero English keywords.

| Op | Name | Effect | Behavior |
|---|---|---|---|
| `@` | call | `( [q] -- ... )` | Execute quotation `[q]` on the active stack |
| `?:` | if-else | `( cond [t] [f] -- ... )` | Pop `cond`, `[t]`, `[f]`; run `[t]` if `cond` truthy, else `[f]` |
| `?.` | when | `( cond [t] -- ... )` | Pop `cond`, `[t]`; run `[t]` if `cond` truthy |
| `?!` | unless | `( cond [f] -- ... )` | Pop `cond`, `[f]`; run `[f]` if `cond` falsy |
| `@:` | while | `( [cond] [body] -- ... )` | Loop: run `[cond]`, pop truthiness; while truthy, run `[body]` and repeat |
| `#:` | repeat | `( n [body] -- ... )` | Run `[body]` `max(n, 0)` times with implicit `_i` bound to `0, 1, ..., n-1` |
| `~:` | map | `( seq [fn] -- list )` | For each item of `seq` (list or string chars), push item on fresh sub-stack (or check net +1), run `[fn]` with `_i` bound, collect 1 output per item into a new list |
| `?~` | filter | `( seq [pred] -- list )` | For each item of `seq`, push item, run `[pred]` with `_i` bound, pop bool; keep item in new list if truthy |
| `!:` | each | `( seq [body] -- )` | For each item of `seq`, push item onto active stack and run `[body]` with `_i` bound (side-effect loop; may leave/modify outer stack) |
| `\|>` | dip | `( x [q] -- ... x )` | Pop `[q]` and `x`, execute `[q]` on the remaining stack, then push `x` back onto TOS |
| `<\|` | keep | `( x [q] -- ... x )` | Pop `[q]`, peek `x` (leaving it on stack), execute `[q]`, then push original `x` onto TOS |
| `\|:` | bi | `( x [q1] [q2] -- ... )` | Pop `[q2]`, `[q1]`, `x`; push `x` and run `[q1]`, then push `x` and run `[q2]` |
| `!?` | try-catch | `( [risky] [handler] -- ... )` | Run `[risky]`; on any error, unwind partial stack pushes and run `[handler]` with `_err` map bound |
| `!!` | throw | `( msg -- )` | Raise `StakUserError(msg)` |
| `^!` | return | `( -- )` | Immediately return from enclosing named `Word` |

> **Sub-stack Rule for `~:` and `?~`:**
> Both `~:` and `?~` evaluate each element's quotation with the element as the sole item on a temporary sub-stack (retaining full lexical access to enclosing locals). The quotation must leave **exactly 1 value** on that sub-stack (otherwise `StackContractError` is raised). This guarantees pure, bug-free pipelines even when mapping complex expressions!

---

## 5. Collections, Strings, Ranges & Explicit Mutation

### 5.1 Non-Mutating Collection & String Operators
| Op | Effect | Behavior |
|---|---|---|
| `#` | `( seq -- int )` | Length of `str`, `list`, `map`, or record field count |
| `$` | `( seq key -- val )` | Index lookup (`str`/`list`, supports negative indices) or key lookup (`map`). Missing key / OOB raises `StakKeyError`. |
| `$:` | `( seq start end -- sub )` | Slice `seq[start:end]` (`str` or `list`). Pass `#_` for open start or open end (`xs 2 #_ $:` = `xs[2:]`). |
| `..>` | `( start end -- list )` | Exclusive integer range `[start, end)` (`1 5 ..>` → `[1, 2, 3, 4]`) |
| `..=` | `( start end -- list )` | Inclusive integer range `[start, end]` (`1 5 ..=` → `[1, 2, 3, 4, 5]`) |
| `<+` | `( list val -- list' )` | Return new list with `val` appended at end |
| `+>` | `( val list -- list' )` | Return new list with `val` prepended at start |
| `^<` | `( list -- list' )` / `( list [key] -- list' )` | Sort ascending (new list). Polymorphic: if TOS is a quotation `[key]`, sorts by key function! |
| `^>` | `( list -- list' )` / `( list [key] -- list' )` | Sort descending (new list). Polymorphic: if TOS is a quotation `[key]`, sorts by key function! |
| `%-` | `( map -- list )` | List of keys of `map` (or field names of a `Record`) |
| `%+` | `( map -- list )` | List of values of `map` (or field values of a `Record`) |
| `%:` | `( map -- list )` | List of 2-element `[key, val]` lists |
| `++` | `( list sep -- str )` | Join list items (stringified via `>s`) with string separator `sep` |
| `~\|` | `( str -- str )` | Trim leading and trailing whitespace (`str.strip()`) |
| `~^` | `( str -- str )` | Uppercase string (`str.upper()`) |
| `~_` | `( str -- str )` | Lowercase string (`str.lower()`) |
| `~/` | `( str old new -- str )` | Replace all occurrences of `old` with `new` |

### 5.2 Explicit Mutating Operators (`!` Prefix)
| Op | Effect | Behavior |
|---|---|---|
| `!<+` | `( list val -- )` | Append `val` to `list` in place (`list.append(val)`) |
| `!<-` | `( list -- val )` | Pop and push last item from `list` in place (`list.pop()`; empty raises `StakValueError`) |
| `!:=` | `( seq key val -- )` | Set `seq[key] = val` in place on `list` or `map` |
| `!-` | `( seq key -- )` | Delete index `key` from `list` or key `key` from `map` in place |

---

## 6. Type Conversions & Inspection

| Op | Effect | Behavior |
|---|---|---|
| `>i` | `( val -- int )` | Convert `int`, `float` (truncates toward 0), `str` (base 10), or `bool` (`#1`→`1`, `#0`→`0`) to `int` |
| `>f` | `( val -- float )` | Convert `int`, `float`, or numeric `str` to `float` |
| `>s` | `( val -- str )` | Human-readable Stak string representation (`#1`→`"#1"`, `#0`→`"#0"`, `#_`→`"#_"`, `str` unchanged) |
| `>b` | `( val -- bool )` | Convert any value to `#1` or `#0` using truthiness rules |
| `>l` | `( val -- list )` | Convert `str`→chars list, `list`→shallow copy, `map`→entries list, Python iterable→`list` |
| `>m` | `( val -- map )` | Convert list of `[k, v]` pairs→`dict`, `map`→shallow copy, `Record`→`dict` of fields |
| `??t` | `( val -- str )` | Push runtime type tag string (`"int"`, `"float"`, `"str"`, `"bool"`, `"null"`, `"list"`, `"map"`, `"quot"`, `"rec:Name"`, `"py"`) |

---

## 7. Standard Library Domains (Punctuation-Prefixed)

Every stdlib domain uses a dedicated 1-character ASCII prefix for instant visual grouping.

### 7.1 Console I/O (`<` / `?>`)
| Op | Effect | Behavior |
|---|---|---|
| `<<` | `( val -- )` | Print `>s` representation to stdout followed by `\n` |
| `<.` | `( val -- )` | Print `>s` representation to stdout without newline (flushed) |
| `<!` | `( val -- )` | Print `>s` representation to stderr followed by `\n` |
| `?>` | `( -- str\|#_ )` | Read one line from stdin (stripping trailing `\n`); pushes `#_` on EOF |
| `?>p` | `( prompt -- str\|#_ )` | Print `prompt` without newline, flush, read one line from stdin (`#_` on EOF) |

### 7.2 Filesystem (`$` Domain)
| Op | Effect | Behavior |
|---|---|---|
| `$<` | `( path -- str )` | Read entire file at `path` as UTF-8 string (raises `StakIOError` on failure) |
| `$>` | `( content path -- )` | Write string `content` to `path`, overwriting if it exists |
| `$>>` | `( content path -- )` | Append string `content` to `path` (creates if missing) |
| `$?` | `( path -- bool )` | Push `#1` if `path` exists (file or dir), else `#0` |
| `$*` | `( dir_path -- list )` | List sorted entry names in directory `dir_path` |
| `$+` | `( dir_path -- )` | Create directory and parents (`mkdir -p`) |
| `$-` | `( path -- )` | Delete file at `path` (raises `StakIOError` if missing or directory) |
| `$/` | `( base part -- path )` | Join path segments (`os.path.join(base, part)`) |

### 7.3 JSON (`%` Domain)
| Op | Effect | Behavior |
|---|---|---|
| `%<` | `( json_str -- val )` | Parse JSON string into native Stak values (`dict`/`list`/`str`/`int`/`float`/`bool`/`None`) |
| `%>` | `( val -- json_str )` | Serialize Stak value to compact JSON string (Records serialize as JSON objects) |
| `%>>` | `( val -- json_str )` | Serialize Stak value to pretty-printed JSON string (2-space indent) |

### 7.4 Regular Expressions (`/` Domain)
Backed by Python's `re` module; use raw single-quoted strings `'...'` for clean patterns!
| Op | Effect | Behavior |
|---|---|---|
| `/?` | `( str pattern -- bool )` | Push `#1` if `re.search(pattern, str)` matches anywhere, else `#0` |
| `/$` | `( str pattern -- list )` | Return list of all matches (`re.findall(pattern, str)`; tuples converted to lists) |
| `/~` | `( str pattern repl -- str )` | Replace all regex matches (`re.sub(pattern, repl, str)`) |
| `/\|` | `( str pattern -- list )` | Split string by regex (`re.split(pattern, str)`) |

### 7.5 Shell & Process (`!` Domain)
| Op | Effect | Behavior |
|---|---|---|
| `!$` | `( cmd -- str )` | Run shell command `cmd`, capture stdout (stripped of trailing newline); raises `StakIOError` if exit code != 0 |
| `!$?` | `( cmd -- map )` | Run shell command `cmd` without throwing; returns `%{ "code" int "out" str "err" str }` |
| `!#` | `( code -- )` | Exit process immediately with integer exit status `code` (`sys.exit(code)`) |
| `!~` | `( secs -- )` | Sleep for `secs` (`int` or `float`) seconds (`time.sleep(secs)`) |

---

## 8. Implicit System Variables (`_` Prefix)

Always available in every module without importing:

| Variable | Type | Value |
|---|---|---|
| `_args` | `list[str]` | CLI arguments passed after the script filename (`sys.argv[1:]`) |
| `_env` | `map[str, str]` | Snapshot of process environment variables (`dict(os.environ)`) |
| `_cwd` | `str` | Current working directory (`os.getcwd()`) |
| `_i` | `int` | Current 0-based loop index (only inside `#:`, `!:`, `~:`, `?~`, `/`, `//`) |
| `_err` | `map` | Caught error map `%{ "kind" ... "msg" ... "file" ... "line" ... "col" ... }` (only inside `!?` handler) |
| `_self` | `quot` | Currently executing word or quotation (for anonymous recursion) |

---

## 9. Python 3 FFI Bridge

Stak scripts have zero-friction access to the entire Python standard library and any installed `pip` package.

### 9.1 Importing & Calling Python
```stak
"urllib.request" =% URLLIB
"pathlib"        =% PATHLIB
"datetime"       =% DT

;; 0-arg method call (.name>)
DT .datetime .now> .isoformat> <<

;; Positional args method call ({ args } obj .name>>)
{ "." } PATHLIB .Path>> :cwd
cwd .resolve> >s <<

;; Positional + keyword args ({ args } %{ kwargs } obj .name%>)
"json" =% JSON
{ %{ "ok" #1 "n" 42 } } %{ "indent" 2 "sort_keys" #1 } JSON .dumps%> <<
```

### 9.2 Calling Bare Python Callables (`@>` and `@%>`)
When a Python function or class constructor is already sitting on the stack (e.g., extracted via `.attr` or returned from another Python call):
- `{ a1 a2 } py_fn @>` → calls `py_fn(a1, a2)` and pushes return value.
- `{ a1 } %{ "k" v } py_fn @%>` → calls `py_fn(a1, k=v)` and pushes return value.
- `{ } py_fn @>` → calls `py_fn()`.

### 9.3 Passing Stak Quotations as Python Callbacks
Every `StakQuotation` implements `__call__(*args)` in the Python runtime:
- When Python invokes a `StakQuotation` callback `cb(a, b)`, the runtime creates a fresh sub-stack `[a, b]`, executes the quotation, and returns:
  - `None` if 0 items remain on the sub-stack,
  - `sub[0]` if 1 item remains,
  - `tuple(sub)` if 2+ items remain.
- This means you can pass Stak quotations directly to Python APIs like `sorted(..., key=...)`, `re.sub(pat, cb, s)`, or GUI/async callbacks!
