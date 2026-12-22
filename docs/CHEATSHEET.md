# Stak (`.sk`) — 1-Page Quick Reference

**Pure 7-bit ASCII · Zero English Keywords · Postfix Stack + Lexical Locals · Transpiles to Python 3**

---

## 1. Literals, Comments & Brackets
| Syntax | Meaning | Syntax | Meaning |
|---|---|---|---|
| `42`, `-7`, `0xFF`, `0b10` | Int (`-5` no space; `5 3 -` sub) | `[ ... ]` | **Quotation** (deferred code / closure) |
| `3.14`, `1e-5` | Float (leading `0.` required) | `{ ... }` | **List** literal (evals on sub-stack) |
| `#1` / `#0` / `#_` | `True` / `False` / `Null` | `%{ k v }` | **Map** literal (even count on sub-stack) |
| `"hi {x}"`, `"""..."""` | Interpolated string (`\{` escapes) | `( a -- b )` | **Stack-effect contract** (checked!) |
| `'raw'`, `'''...'''` | Raw string (ideal for regex) | `;;` / `;[ ;]` | Line comment / nestable block comment |

## 2. Contextual Rule #1 (Casing) & #2 (Attached Sigils — No Space!)
| Pattern | Role / Meaning | Pattern | Role / Meaning |
|---|---|---|---|
| `name` (`a-z...`) | Push **local** variable | `:x` / `:_` | Bind immutable local / discard TOS |
| `Word` (`TitleCase`) | **Invoke** word (or Record type) | `::x` / `:=x` | Bind **mutable** local / reassign mutable |
| `CONST` (`ALL_CAPS`) | Push **constant** or module | `:CONST` | Bind immutable constant |
| `_name` (`_...`) | **Implicit** (`_i`, `_err`, `_args`, `_env`, `_cwd`, `_self`) | `:{ a *r }` / `:%{ k }` | Destructure list / map keys |
| `&Word` / `@x` | Quote ref without call / invoke ref | `^Rec` / `?Rec` | Construct record / test `is Rec` |
| `.f` / `.=f` / `.!f` | Get field / copy-set / **mutate-set** | `MOD.Word` / `MOD.C` | Stak module export (`MOD.&W`, `MOD.^R`) |
| `.m>` / `.m>>` / `.m%>` | Call Py method `()` / `(*a)` / `(*a,**kw)` | `@>` / `@%>` | Call bare Py callable `(*a)` / `(*a,**kw)` |

## 3. Definitions & Imports (Postfix)
| Form | Meaning | Form | Meaning |
|---|---|---|---|
| `[ body ] ( a -- b ) =: Word` | Define word (contract optional) | `"./u.sk" => U` | Import local Stak module as `U` |
| `{ "x" "y" } ^= Vec` | Define record `Vec` | `"json" =% J` | Import Python 3 module as `J` |

## 4. Stack Manipulation
| Op | Effect | Name | Op | Effect | Name |
|---|---|---|---|---|---|
| `..` | `( a -- a a )` | dup | `~>` | `( a b c -- b c a )` | rot |
| `..2` | `( a b -- a b a b )` | 2dup | `<~` | `( a b c -- c a b )` | unrot |
| `.,` | `( a -- )` | drop | `,.` | `( a b -- b )` | nip |
| `.,2` | `( a b -- )` | 2drop | `<>` | `( a b -- b a b )` | tuck |
| `><` | `( a b -- b a )` | swap | `#?` | `( -- n )` | stack depth |
| `.^` | `( a b -- a b a )` | over | | | |

## 5. Polymorphic Math, Logic & Comparisons (Contextual Rule #3)
| Op | Numbers | Strings / Lists / Maps / Quotations |
|---|---|---|
| `+` | add | concat `str`/`list`; merge `map` (new copy) |
| `-` | sub | strip substr; list diff; remove map key |
| `*` | mul | repeat `str` or `list` `n` times |
| `/` | float div | split `str`; chunk `list`; **fold** `seq init [fn] /` |
| `//` | floor div | **fold1** (no init): `seq [fn] //` |
| `%` / `**` / `~-` | mod / pow / negate | `~-` also reverses `str` or `list` |
| `== != < <= > >=` | strict compare (`#1 != 1`) | `&&` / `\|\|` short-circuit if both args are `[q]` |
| `!` / `??` / `~=` | NOT / null-coalesce / `in` | `val seq ~=` checks membership |

## 6. Control Flow & Combinators
| Op | Effect | Meaning | Op | Effect | Meaning |
|---|---|---|---|---|---|
| `@` | `( [q] -- ... )` | execute `[q]` | `~:` | `( seq [fn] -- list )` | **map** (`_i`) |
| `?:` | `( c [t] [f] -- )` | **if / else** | `?~` | `( seq [p] -- list )` | **filter** (`_i`) |
| `?.` | `( c [t] -- )` | **when** (if) | `!:` | `( seq [b] -- )` | **each** (`_i`) |
| `?!` | `( c [f] -- )` | **unless** | `\|>` | `( x [q] -- ... x )` | dip |
| `@:` | `( [c] [b] -- )` | **while** | `<\|` / `\|:` | keep / bi | `( x [q1] [q2] \|: )` |
| `#:` | `( n [b] -- )` | **repeat** `n` (`_i`) | `!?` / `!!` / `^!` | try-catch (`_err`) / throw / return |

## 7. Collections, Strings, Mutation & Conversions
- **Query & Build:** `#` len · `$` index/key · `$:` slice (`#_` open) · `..>` / `..=` range (excl/incl) · `<+` append copy · `+>` prepend copy · `^<` / `^>` sort asc/desc (opt `[key]`)
- **Maps & Strings:** `%-` keys · `%+` values · `%:` entries · `++` join · `~|` trim · `~^` upper · `~_` lower · `~/` replace
- **Explicit Mutation (`!`):** `!<+` push in-place · `!<-` pop in-place · `!:=` set `( seq k v -- )` · `!-` del `( seq k -- )`
- **Convert & Inspect:** `>i` int · `>f` float · `>s` str · `>b` bool · `>l` list · `>m` map · `??t` type tag

## 8. Stdlib Domains (1-Char Prefix)
| Domain | Operators |
|---|---|
| **I/O** | `<<` println · `<.` print · `<!` stderr · `?>` readline (`#_` EOF) · `?>p` prompt+read |
| **Files (`$`)** | `$<` read · `$>` write · `$>>` append · `$?` exists · `$*` listdir · `$+` mkdir-p · `$-` rm · `$/` path-join |
| **JSON (`%`)** | `%<` parse · `%>` compact dump · `%>>` pretty dump |
| **Regex (`/`)** | `/?` search bool · `/$` findall · `/~` replace `( s pat repl -- s )` · `/\|` split |
| **Shell (`!`)** | `!$` run→stdout (throws) · `!$?` run→`%{code out err}` · `!#` exit(code) · `!~` sleep(secs) |
