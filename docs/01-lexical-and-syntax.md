# 01 — Lexical Structure & Formal Syntax

This document specifies the exact lexical rules, token classes, contextual disambiguation rules, and formal EBNF grammar of **Stak v1.0**. Any compliant Stak lexer and parser must follow these rules strictly.

---

## 1. Source Encoding & Character Set

1. Source files use UTF-8 encoding with extension `.sk`.
2. **Strict ASCII Code Rule:** Outside of string literals and comments, **only printable 7-bit ASCII (`0x20`–`0x7E`) and ASCII whitespace (`0x09` `\t`, `0x0A` `\n`, `0x0D` `\r`) are valid**.
   - Any non-ASCII byte encountered in code position raises a `LexError` with a hint pointing to the offending character.
   - UTF-8 characters (including emojis or accented text) are permitted inside string literals and comments.
3. **Free-Form Whitespace:** Spaces, tabs, and newlines are token separators only. Indentation has **no semantic meaning**; blocks are delimited exclusively by explicit ASCII brackets (`[ ]`, `{ }`, `%{ }`, `( )`).
4. **No Commas as Separators:** Bare `,` is not a list or argument separator (items are separated by whitespace). If the lexer encounters a bare `,` not forming `,.`, it raises a `LexError`:
   > `Unexpected ',' — Stak separates items with whitespace, not commas (did you mean '.,' to drop or ',.' to nip?)`

---

## 2. Comments

Stak has two comment forms, both skipped by the lexer:

| Form | Syntax | Notes |
|---|---|---|
| Line comment | `;; ...` | Extends from `;;` to the next `\n` or EOF. |
| Block comment | `;[ ... ;]` | **Nestable.** `;[ outer ;[ inner ;] still commented ;]` is valid. Unterminated `;[` raises `LexError`. |

*Note:* A bare `;` not followed by `;`, `[`, or `]` is a `LexError`.

---

## 3. Literals (Zero English Keywords)

### 3.1 Integers
- Decimal: `[0-9][0-9_]*` (e.g., `0`, `42`, `1_000_000`)
- Negative literal: `-` immediately followed by `[0-9]` with **no whitespace** (e.g., `-7`, `-1_000`).
  - *Disambiguation:* `5 -3 +` pushes `5`, pushes `-3`, then adds (`2`). `5 3 -` pushes `5`, pushes `3`, then subtracts (`2`).
- Hexadecimal: `0x[0-9a-fA-F][0-9a-fA-F_]*` (e.g., `0xFF`, `0xdead_beef`)
- Binary: `0b[01][01_]*` (e.g., `0b1010_0101`)
- Octal: `0o[0-7][0-7_]*` (e.g., `0o755`)
- Trailing underscores (`100_`) or double underscores (`1__0`) are `LexError`.

### 3.2 Floats
- `[ - ]? [0-9][0-9_]* '.' [0-9][0-9_]* ([eE] [+-]? [0-9][0-9_]*)?`
- Or scientific integer form: `[ - ]? [0-9][0-9_]* [eE] [+-]? [0-9][0-9_]*`
- Examples: `3.14`, `-0.5`, `1_000.25`, `1e-5`, `2.5E+3`.
- A leading dot `.5` is **not** a float (`.` starts field access or dot-digraphs); write `0.5`.

### 3.3 Booleans & Null
English words `true`, `false`, `null`, `None` are ordinary identifiers—not literals. Stak uses three `#`-prefixed literal tokens:

| Token | Runtime Value | Meaning |
|---|---|---|
| `#1` | Python `True` | Boolean true |
| `#0` | Python `False` | Boolean false |
| `#_` | Python `None` | Null / absence of value |

### 3.4 Strings

| Form | Delimiter | Escapes | Interpolation |
|---|---|---|---|
| Interpolated string | `"..."` | `\n`, `\r`, `\t`, `\\`, `\"`, `\{`, `\}` | Yes: `{expr}` |
| Multiline interpolated | `"""..."""` | Same as `"..."` | Yes: `{expr}` |
| Raw string | `'...'` | Only `\'` and `\\` | No |
| Multiline raw string | `'''...'''` | Only `\'` and `\\` | No |

#### Interpolation Rule (`{expr}` inside `"..."` / `"""..."""`)
- Inside an interpolated string, `{` begins an embedded Stak expression terminated by its matching `}` (respecting nested `{ ... }` list literals and strings inside the interpolation).
- The embedded expression runs on a **fresh temporary sub-stack** with access to all enclosing lexical locals.
- It must produce **exactly 1 value** on that sub-stack (otherwise raises `StackContractError`), which is converted via Stak's stringifier (`>s`).
- Example: `"Total: {price qty *}"`, `"User: {user .name}"`.
- To emit literal braces inside `"..."`, escape them as `\{` and `\}`.

---

## 4. Contextual Rule #1: Case-Based Identifier Roles

Every identifier matches `[a-zA-Z_][a-zA-Z0-9_]*` and is classified **strictly at lex time** into one of four disjoint token types:

| Token Class | Regex | Semantic Role (when bare) | Examples |
|---|---|---|---|
| `IDENT_LOCAL` | `^[a-z][a-zA-Z0-9_]*$` | **Lexical variable** — pushes its current value | `x`, `nums`, `total_sum`, `v2` |
| `IDENT_WORD` | `^[A-Z][a-zA-Z0-9_]*$` containing at least one `[a-z]` | **Word (function) or Record type** — invokes the word directly | `Double`, `FizzBuzz`, `HttpGet`, `Vec`, `A1b` |
| `IDENT_CONST` | `^[A-Z][A-Z0-9_]*$` (no lowercase letters) | **Constant or Module/FFI namespace** — pushes immutable value/namespace | `PI`, `MAX_RETRY`, `JSON`, `UTILS`, `X` |
| `IDENT_IMPLICIT` | `^_[a-zA-Z0-9_]*$` | **Implicit / contextual / internal variable** — pushes implicit value | `_`, `_i`, `_err`, `_args`, `_env`, `_cwd`, `_self`, `_tmp` |

> **Design Note:** Because `IDENT_WORD` requires at least one lowercase letter while `IDENT_CONST` forbids lowercase letters, the four classes partition all valid identifiers with **zero overlap**. A 1-letter uppercase identifier like `N` is always `IDENT_CONST`; a word name must have at least 2 characters with a lowercase letter (e.g., `Fn`, `Go`, `Sum`).

---

## 5. Contextual Rule #2: Whitespace-Sensitive Attached Sigils

A sigil **immediately adjacent** to an identifier (zero whitespace between them) lexes as a single **Sigil-Identifier token**. The same punctuation separated by whitespace lexes as a standalone operator.

### 5.1 Variable & Constant Sigils

| Token Form | Allowed Target | Token Type | Meaning |
|---|---|---|---|
| `:name` | `IDENT_LOCAL`, `IDENT_IMPLICIT` | `BIND_IMMUT` | Pop TOS into new **immutable** lexical local (`:_` pops and discards) |
| `::name` | `IDENT_LOCAL`, `IDENT_IMPLICIT` | `BIND_MUT` | Pop TOS into new **mutable** lexical local |
| `:=name` | `IDENT_LOCAL`, `IDENT_IMPLICIT` | `ASSIGN_MUT` | Pop TOS and reassign existing **mutable** lexical local |
| `:NAME` | `IDENT_CONST` | `BIND_CONST` | Pop TOS into immutable constant (module or block scope) |
| `:{ ... }` | Destructuring list pattern | `DESTRUCT_LIST_OPEN` | Pop list from TOS and bind elements (`:{ a b _ }` or `:{ head *tail }`) |
| `:%{ ... }` | Destructuring map pattern | `DESTRUCT_MAP_OPEN` | Pop map from TOS and bind keys by local name (`:%{ host port }`) |

*Disambiguation:* Bare `:` followed by whitespace is a `LexError`. `:{` and `:%{` are only valid when `:` immediately precedes `{` or `%{`.

### 5.2 Callable & Reference Sigils

| Token Form | Allowed Target | Token Type | Meaning |
|---|---|---|---|
| `&Word` / `&x` | `IDENT_WORD`, `IDENT_LOCAL`, `IDENT_IMPLICIT` | `QUOTE_REF` | Push callable reference without invoking it |
| `@x` / `@Word` | `IDENT_LOCAL`, `IDENT_IMPLICIT`, `IDENT_WORD` | `INVOKE_REF` | Execute the quotation/callable stored in `x` (or invoke `Word`) |

*Disambiguation:*
- `&` attached to ident → `QUOTE_REF`; standalone `&&` → logical AND; bare `&` followed by space → `LexError`.
- `@` attached to ident → `INVOKE_REF`; standalone `@` → execute TOS quotation; `@:` → while; `@>` / `@%>` → Python FFI call.

### 5.3 Field, Attribute & Python Method Sigils

The `.` sigil accesses fields on Records, keys on Maps, or attributes/methods on Python objects. Any valid identifier (`[a-zA-Z_][a-zA-Z0-9_]*`) may follow the dot prefix.

| Token Form | Token Type | Stack Effect | Meaning |
|---|---|---|---|
| `.name` | `ATTR_GET` | `( obj -- val )` | Get record field, map key `"name"`, or Python `getattr(obj, "name")` |
| `.=name` | `ATTR_SET` | `( obj val -- obj' )` | Non-mutating update on record/map (returns new copy); sets attr and returns `obj` on Python object |
| `.!name` | `ATTR_MUT` | `( obj val -- )` | In-place mutation of record/map key or Python `setattr(obj, "name", val)` |
| `.name>` | `METHOD_CALL0` | `( obj -- res )` | Call 0-argument method `obj.name()` |
| `.name>>` | `METHOD_CALLN` | `( args obj -- res )` | Call positional-args method `obj.name(*args)` (`args` is a list) |
| `.name%>` | `METHOD_CALLKW` | `( args kwargs obj -- res )` | Call method `obj.name(*args, **kwargs)` (`args` list, `kwargs` map) |

*Disambiguation:* `.` followed by `[a-zA-Z_]` is `ATTR_GET` (or `METHOD_CALL*` if immediately followed by `>`, `>>`, or `%>`). `.` followed by `=` + ident is `ATTR_SET`. `.` followed by `!` + ident is `ATTR_MUT`. `.` followed by `.`, `,`, or `^` is a standalone stack digraph (`..`, `.,`, `.^`).

### 5.4 Record Sigils

| Token Form | Allowed Target | Token Type | Meaning |
|---|---|---|---|
| `^Word` | `IDENT_WORD` | `REC_NEW` | Pop field values in declared order and construct record `Word` |
| `?Word` | `IDENT_WORD` | `REC_IS` | Push `#1` if TOS is an instance of record `Word`, else `#0` |

*Disambiguation:* `^` attached to `IDENT_WORD` is `REC_NEW`; standalone `^=`, `^!`, `^<`, `^>` are operators. `?` attached to `IDENT_WORD` is `REC_IS`; standalone `?:`, `?.`, `?!`, `?~`, `??`, `??t`, `?>`, `?>p` never start with an uppercase letter.

### 5.5 Qualified Module Member Access

When accessing members of an imported Stak module bound to `IDENT_CONST` (e.g., `UTILS`):

| Token Form | Token Type | Meaning |
|---|---|---|
| `MOD.Word` | `QUAL_WORD` | Invoke exported word `Word` from module `MOD` |
| `MOD.CONST` | `QUAL_CONST` | Push exported constant `CONST` from module `MOD` |
| `MOD.&Word` | `QUAL_REF` | Push reference to exported word `Word` from `MOD` |
| `MOD.^Rec` | `QUAL_REC_NEW` | Construct exported record `Rec` from `MOD` |
| `MOD.?Rec` | `QUAL_REC_IS` | Test instance of exported record `Rec` from `MOD` |

*Note:* Qualified access has **zero whitespace** around `.` (`UTILS.Slugify`). With whitespace (`JSON .dumps>>`), `JSON` pushes the Python module object onto the stack and `.dumps>>` invokes its Python method! This distinction is intentional and crystal clear:
- **Stak module export:** `UTILS.Slugify` (no space — direct static module lookup)
- **Python module attribute/method:** `JSON .loads>>` or `MATH .pi` (space — pushes module object, then applies `.attr`/`.method>>` postfix!)

---

## 6. Delimiters & Stack-Effect Contracts

Because Stak is strictly postfix, grouping parentheses `(3 + 4)` do not exist. Therefore all four ASCII bracket pairs have dedicated, unambiguous meanings:

| Delimiters | Construct | Notes |
|---|---|---|
| `[` ... `]` | **Quotation** | Deferred executable code block / closure. Pushed as a first-class value. |
| `{` ... `}` | **List literal** | Evaluates body on a fresh sub-stack; collects all items left on it into a Python `list`. |
| `%{` ... `}` | **Map literal** | Evaluates body on a fresh sub-stack; requires an even number of items (`k1 v1 k2 v2 ...`) and builds a Python `dict`. |
| `(` ... `)` | **Stack-effect contract** | Optional contract annotation attached immediately before `=:` (word def) or after `]` (checked quotation). Syntax: `( in1 in2 -- out1 )`. |

### Stack-Effect Contract Syntax
Inside `(` ... `)`:
- Items before `--` declare expected inputs (bottom-to-top order, rightmost is TOS).
- `--` separates inputs from outputs (required).
- Items after `--` declare expected outputs (bottom-to-top order, rightmost is TOS).
- Optional type tags may be attached with `:type` (e.g., `( n:int -- res:int )`).
- A leading `*` on an item denotes a variadic/row-polymorphic stack portion (e.g., `( *a [q] -- *b )`), which disables exact depth delta enforcement while documenting intent.
- Examples:
  - `( -- )` — consumes 0, produces 0
  - `( a b -- sum )` — consumes 2, produces 1 (net delta `-1`, minimum depth `2`)
  - `( n:int -- res:int )` — consumes 1 `int`, produces 1 `int`
  - `( seq:list [fn] -- out:list )` — consumes `list` and `quot`, produces `list`

---

## 7. Complete Standalone Operator & Digraph Catalog

The lexer uses **maximal munch (longest-match)** across all punctuation tokens. Every token below is prefix-disjoint from attached sigils and from every other token.

### 7.1 Stack Operations
`..` `..2` `.,` `.,2` `><` `.^` `~>` `<~` `,.` `<>` `#?`

### 7.2 Arithmetic & Polymorphic Operators
`+` `-` `*` `/` `//` `%` `**` `~-`

### 7.3 Comparison, Logic & Membership
`==` `!=` `<` `<=` `>` `>=` `&&` `||` `!` `??` `~=`

### 7.4 Control Flow & Higher-Order Combinators
`@` `?:` `?.` `?!` `@:` `#:` `~:` `?~` `!:` `|>` `<|` `|:` `!?` `!!` `^!`

### 7.5 Definitions, Imports & Python Callables
`=:` `^=` `=>` `=%` `@>` `@%>`

### 7.6 Collections, Strings, Ranges & Explicit Mutation
`#` `$` `$:` `..>` `..=` `<+` `+>` `^<` `^>` `%-` `%+` `%:` `++` `~|` `~^` `~_` `~/`
Mutating: `!<+` `!<-` `!:=` `!-`

### 7.7 Type Conversions & Inspection
`>i` `>f` `>s` `>b` `>l` `>m` `??t`

### 7.8 Standard Library Domains
- **Console I/O:** `<<` `<.` `<!` `?>` `?>p`
- **Filesystem:** `$<` `$>` `$>>` `$?` `$*` `$+` `$-` `$/`
- **JSON:** `%<` `%>` `%>>`
- **Regex:** `/?` `/$` `/~` `/|`
- **Shell / Process:** `!$` `!$?` `!#` `!~`

> **Token Uniqueness Guarantee:** Every standalone operator above is 100% unique and prefix-disjoint from all attached sigils (`:`, `&`, `@`, `.`, `^`, `?`). Under maximal-munch tokenization, there is zero lexical ambiguity anywhere in Stak v1.0.

---

## 8. Formal Grammar (EBNF)

```ebnf
program         = { item } EOF ;

item            = word_def
                | record_def
                | import_stak
                | import_py
                | expr ;

(* Definitions & Imports — postfix forms *)
word_def        = quotation [ contract ] "=:" IDENT_WORD ;
record_def      = list_lit "^=" IDENT_WORD ;
import_stak     = STRING_LIT "=>" IDENT_CONST ;
import_py       = STRING_LIT "=%" IDENT_CONST ;

(* Core expressions — all execute left-to-right on the operand stack *)
expr            = literal
                | quotation [ contract ]
                | list_lit
                | map_lit
                | destruct_list
                | destruct_map
                | binding_sigil
                | ref_or_invoke
                | attr_or_method
                | record_sigil
                | qualified_ref
                | identifier
                | operator ;

literal         = INT_LIT
                | FLOAT_LIT
                | BOOL_LIT       (* #1 | #0 *)
                | NULL_LIT       (* #_ *)
                | STRING_LIT     (* raw or interpolated *) ;

quotation       = "[" { item } "]" ;
list_lit        = "{" { expr } "}" ;
map_lit         = "%{" { expr } "}" ;

destruct_list   = ":{" { destruct_target } [ "*" IDENT_LOCAL ] "}" ;
destruct_map    = ":%{" { IDENT_LOCAL } "}" ;
destruct_target = IDENT_LOCAL | IDENT_IMPLICIT ;

contract        = "(" { contract_slot } "--" { contract_slot } ")" ;
contract_slot   = [ "*" ] ( IDENT_LOCAL | IDENT_IMPLICIT | "[" IDENT_LOCAL "]" ) [ ":" type_tag ] ;
type_tag        = "int" | "float" | "num" | "str" | "bool" | "null"
                | "list" | "map" | "quot" | "any" | IDENT_WORD ;

binding_sigil   = BIND_IMMUT     (* :x | :_ *)
                | BIND_MUT       (* ::x *)
                | ASSIGN_MUT     (* :=x *)
                | BIND_CONST     (* :CONST *) ;

ref_or_invoke   = QUOTE_REF      (* &Word | &x *)
                | INVOKE_REF     (* @x | @Word *) ;

attr_or_method  = ATTR_GET       (* .name *)
                | ATTR_SET       (* .=name *)
                | ATTR_MUT       (* .!name *)
                | METHOD_CALL0   (* .name> *)
                | METHOD_CALLN   (* .name>> *)
                | METHOD_CALLKW  (* .name%> *) ;

record_sigil    = REC_NEW        (* ^Word *)
                | REC_IS         (* ?Word *) ;

qualified_ref   = QUAL_WORD      (* MOD.Word *)
                | QUAL_CONST     (* MOD.CONST *)
                | QUAL_REF       (* MOD.&Word *)
                | QUAL_REC_NEW   (* MOD.^Rec *)
                | QUAL_REC_IS    (* MOD.?Rec *) ;

identifier      = IDENT_LOCAL    (* push local *)
                | IDENT_WORD     (* call word *)
                | IDENT_CONST    (* push const/module *)
                | IDENT_IMPLICIT (* push implicit *) ;

operator        = OP_STACK | OP_ARITH | OP_CMP | OP_LOGIC
                | OP_COMB  | OP_COLL  | OP_MUT | OP_CONV
                | OP_IO    | OP_FS    | OP_JSON | OP_REGEX
                | OP_SHELL | OP_FFI ;
```

### Parser Disambiguation Notes
1. **`word_def` vs. bare `quotation`:** When the parser parses a `quotation` optionally followed by a `contract`, it peeks at the next token.
   - If the next token is `=:`, it consumes `=:` + `IDENT_WORD` and constructs a `WordDef` AST node.
   - Otherwise, it emits a `Quotation` expression node (with optional attached contract checked on invocation).
2. **`record_def` vs. `list_lit`:** After parsing `list_lit`, peek at the next token: if `^=`, consume `^=` + `IDENT_WORD` and validate that every element inside the list literal is a plain string literal (field names), producing a `RecordDef` node.
3. **`import_stak` / `import_py` vs. `STRING_LIT`:** After parsing a non-interpolated `STRING_LIT`, peek for `=>` or `=%`; if present, consume the operator + `IDENT_CONST` to produce `ImportStak` or `ImportPy`.
4. **Top-level vs. Nested Definitions:** `word_def` is valid both at module top-level (exported) and inside quotations (private lexical helper word). `record_def`, `import_stak`, and `import_py` are permitted at module top-level (and inside quotations for scoped helpers/lazy imports).
5. **Zero Operator Precedence:** Because every operator is strictly postfix, there is **no operator precedence table and no associativity ambiguity**. Evaluation order is always strictly left-to-right.
