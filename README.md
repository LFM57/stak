# Stak (`.sk`)

**Stak** is a general-purpose, stack-based, postfix scripting language designed to be **impenetrable to anyone who hasn't studied its 1-page manual**, yet **fast to type, consistent, and genuinely practical** for everyday CLI tools, automation, and algorithms.

Stak is written in **100% printable 7-bit ASCII** (zero Unicode glyphs, zero English keywords), transpiles cleanly to **Python 3**, and combines postfix stack pipelines with lexical locals, quotations, optional stack-effect contracts, and seamless Python 3 module interop.

---

## Design Philosophy: "Good Obscurity"

Most cryptic languages fail at usability because they use *arbitrary* obscurity (fighting muscle memory, random trivia, or tedious boilerplate). Stak achieves **good obscurity** through five disciplined principles:

1. **Zero English Keywords, Zero Unicode:** Every built-in operation—including booleans (`#1`, `#0`), null (`#_`), conditionals (`?:`), loops (`@:`, `#:`, `!:`), and definitions (`=:`)—is a pure ASCII symbol or 2–3 character digraph. Typeable on any standard keyboard without input methods.
2. **Postfix Stack Flow + Lexical Locals:** Data flows left-to-right through an operand stack (`3 4 + 5 *`), eliminating grouping parentheses completely. Whenever holding multiple named states is clearer than stack shuffling, pop values straight into lexical locals (`:x`).
3. **Three Contextual Rules:** Meaning shifts predictably based on:
   - **Casing:** `lowercase` = locals, `TitleCase` = words (functions) & record types, `UPPER_CASE` = constants & modules, `_prefix` = implicit/contextual variables.
   - **Attached vs. Spaced Sigils:** `:x` binds, `::x` binds mutable, `:=x` reassigns, `&Foo` quotes without calling, `@x` invokes, `.field` accesses a field/attribute.
   - **Type/Quotation Polymorphism:** Operators adapt cleanly to operand types (e.g., `/` divides numbers, splits strings, chunks lists, or folds a quotation `[ ... ]` over a sequence).
4. **Python 3 Batteries Included:** Stak transpiles directly to Python 3, reusing native `list` and `dict` values underneath and offering a first-class Python FFI bridge (`"json" =% JSON`) alongside its own cryptic standard library.
5. **Ergonomic Developer Experience:** Cryptic source code does *not* mean cryptic errors. The `stak` transpiler provides plain-English diagnostics with exact source line/column pointers, live stack dumps, optional runtime stack-effect contracts `( a b -- c )`, and a VS Code TextMate syntax highlighting spec.

---

## Quick Taste

```stak
;; Keep numbers > 5, double them, and print the result
{ 2 6 3 9 5 8 } [ 5 > ] ?~ [ 2 * ] ~: :res
"Result: {res}" <<

;; Recursive factorial with a checked stack-effect contract
[ .. 1 <= [ ., 1 ] [ .. 1 - Fact * ] ?: ] ( n -- n! ) =: Fact
5 Fact <<

;; Define a lightweight record and use Python 3's math module
{ "x" "y" } ^= Vec
"math" =% MATH
[ .. .x 2 ** >< .y 2 ** + :sq { sq } MATH .sqrt>> ] ( vec -- len ) =: Norm
3 4 ^Vec Norm <<   ;; 5.0
```

To an outsider glancing at your screen, this looks like corrupted regex or line noise. To someone who has read the 1-page cheat sheet, it reads cleanly from left to right.

---

## Documentation Index

Read the specification in order before implementing the transpiler, or jump straight to the Cheat Sheet for daily reference:

| # | Document | Contents |
|---|---|---|
| 0 | [CHEATSHEET.md](docs/CHEATSHEET.md) | 1-page printable quick reference of every literal, sigil, operator, and stdlib digraph |
| 1 | [01-lexical-and-syntax.md](docs/01-lexical-and-syntax.md) | Character set, comments, literals, casing rules, attached sigils, maximal-munch token catalog, and formal EBNF grammar |
| 2 | [02-semantics-and-types.md](docs/02-semantics-and-types.md) | Operand stack execution model, lexical scoping & closures, dynamic types, stack-effect contracts, records, mutability, and errors |
| 3 | [03-operators-and-stdlib.md](docs/03-operators-and-stdlib.md) | Complete specification of every stack op, polymorphic operator, combinator, stdlib domain (I/O, files, JSON, regex, shell), modules, and Python 3 FFI |
| 4 | [04-transpiler-architecture.md](docs/04-transpiler-architecture.md) | End-to-end Python 3 implementation blueprint: package layout, Lexer, Parser, AST, Codegen rules, Runtime module, Source maps, CLI/REPL, and test strategy |
| 5 | [05-examples-and-cookbook.md](docs/05-examples-and-cookbook.md) | Complete sample programs (FizzBuzz, RPN calculator, JSON log analyzer, file/regex utility, Python FFI script) with side-by-side Python equivalents |
| 6 | [06-editor-and-dx.md](docs/06-editor-and-dx.md) | VS Code TextMate grammar specification, color-coding scheme by role, and CLI/REPL UX guidelines |

---

## Target Toolchain

- **Source file extension:** `.sk`
- **CLI entrypoint:** `stak`
- **Implementation language:** Python 3.11+
- **Compilation target:** Python 3.11+ (in-process execution via `stak run`, emitted source via `stak build`, interactive session via `stak repl`)
