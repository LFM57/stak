<div align="center">

```text
   _____ _______       _  __
  / ____|__   __|/\   | |/ /
 | (___    | |  /  \  | ' /
  \___ \   | | / /\ \ |  <
  ____) |  | |/ ____ \| . \
 |_____/   |_/_/    \_\_|\_\
```

### An ASCII-only, postfix, stack-based scripting language transpiled to Python 3

*Impenetrable at a glance. Fast to type, consistent, and genuinely practical once you've read the 1-page cheat sheet.*

<p>
  <img src="https://img.shields.io/badge/version-0.1.0-111827?style=flat-square" alt="Version 0.1.0" />
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/dependencies-zero-10B981?style=flat-square" alt="Zero Runtime Dependencies" />
  <img src="https://img.shields.io/badge/charset-7--bit%20ASCII-6366F1?style=flat-square" alt="100% 7-bit ASCII" />
  <img src="https://img.shields.io/badge/editor-VS%20Code%20%2B%20LSP-007ACC?style=flat-square&logo=visualstudiocode&logoColor=white" alt="VS Code + LSP" />
</p>

<p>
  <a href="#quick-start">Quick Start</a> •
  <a href="#quick-taste">Quick Taste</a> •
  <a href="#cli--repl">CLI &amp; REPL</a> •
  <a href="#vs-code--lsp">VS Code &amp; LSP</a> •
  <a href="#how-stak-works">How It Works</a> •
  <a href="#documentation">Docs</a>
</p>

</div>

---

## Quick Start

**Requirements:** Python **3.11+** (zero third-party runtime dependencies).

### 1. Install

```bash
git clone https://github.com/LFM57/stak.git
cd stak
pip install -e .
```

### 2. Run Stak

```bash
# Run a one-liner from stdin
echo '"Hello from Stak!" <<' | stak run -

# Run a bundled example
stak run tests/fixtures/pipeline.sk

# Launch the interactive REPL
stak repl
```

> [!TIP]
> Keep the **[1-Page Cheat Sheet](docs/CHEATSHEET.md)** open while exploring—or install the **[VS Code extension](#vs-code--lsp)** for hover docs on all 103 operators and English mnemonic autocomplete (typing `dup`, `filter`, or `println` suggests `..`, `?~`, `<<`).

---

## Quick Taste

```stak
;; 1. Keep numbers > 5, double them, and print the result
{ 2 6 3 9 5 8 } [ 5 > ] ?~ [ 2 * ] ~: :res
"Result: {res}" <<

;; 2. Recursive factorial with a runtime-checked stack-effect contract
[ .. 1 <= [ ., 1 ] [ .. 1 - Fact * ] ?: ] ( n:int -- res:int ) =: Fact
5 Fact <<

;; 3. Lightweight record + Python 3's standard math module
{ "x" "y" } ^= Vec
"math" =% MATH
[ .. .x 2 ** >< .y 2 ** + :sq { sq } MATH .sqrt>> ] ( vec -- len:float ) =: Norm
3 4 ^Vec Norm <<
```

**Output:**

```text
Result: [12, 18, 16]
120
5.0
```

<details>
<summary><strong>Decode this snippet (side-by-side with Python)</strong></summary>

| Stak | Meaning | Python Equivalent |
|---|---|---|
| `{ 2 6 3 9 5 8 }` | List literal | `[2, 6, 3, 9, 5, 8]` |
| `[ 5 > ] ?~` | Filter (`?~`) with quotation `[ 5 > ]` | `[x for x in xs if x > 5]` |
| `[ 2 * ] ~:` | Map (`~:`) with quotation `[ 2 * ]` | `[x * 2 for x in xs]` |
| `:res` | Bind top of stack to immutable local `res` | `res = ...` |
| `"Result: {res}" <<` | String interpolation + print line (`<<`) | `print(f"Result: {res}")` |
| `..` / `.,` / `><` | Stack ops: `dup` / `drop` / `swap` | *(operand stack primitives)* |
| `( n:int -- res:int )` | Runtime-checked stack-effect contract | Depth & type assertions on entry/exit |
| `=: Fact` | Define `TitleCase` word `Fact` | `def Fact(n: int) -> int:` |
| `{ "x" "y" } ^= Vec` | Define nominal record type `Vec(x, y)` | `@dataclass class Vec: x; y` |
| `"math" =% MATH` | Import Python 3 module `math` as `MATH` | `import math as MATH` |
| `{ sq } MATH .sqrt>>` | Call Python method `MATH.sqrt(sq)` | `MATH.sqrt(sq)` |

Want more? Try the runnable cookbook scripts in [`tests/fixtures/`](tests/fixtures/) (`fizzbuzz.sk`, `pipeline.sk`, `geometry.sk`, `calc.sk`, `logs.sk`, `py_bridge.sk`, `scan.sk`).

</details>

---

## Highlights

| Feature | What You Get |
|---|---|
| **100% 7-bit ASCII** | Zero English keywords and zero Unicode glyphs. Every built-in—booleans (`#1`, `#0`), null (`#_`), branching (`?:`), loops (`@:`, `#:`, `!:`), and definitions (`=:`)—is typeable on any standard keyboard. |
| **Postfix + Lexical Locals** | Data flows left-to-right (`3 4 + 5 *`) with no grouping parentheses. Pop values into lexical locals (`:x`), mutable boxes (`::x`), and closures whenever naming beats stack shuffling. |
| **Checked Stack Contracts** | Optional `( a:int b:int -- sum:int )` annotations verify stack depth and operand types at runtime (disable anytime with `--no-contracts`). |
| **Batteries Included + Python FFI** | Built-in cryptic stdlib for files (`$`), JSON (`%`), regex (`/`), and shell (`!`), plus direct Python 3 interop (`"json" =% JSON`) over native Python lists and dicts. |
| **Plain-English Diagnostics** | Cryptic source code does *not* mean cryptic errors—every error reports exact `.sk` line/column pointers, live stack snapshots, call traces, and hints. |
| **Complete Zero-Dep Toolchain** | Ships with the `stak` CLI, standalone Python codegen (`stak build`), live-stack REPL, stdio LSP (`stak lsp`), and a zero-npm-dependency VS Code extension. |

---

## CLI & REPL

### Commands

| Command | Description | Example |
|---|---|---|
| `stak run <file>` | Transpile and run a `.sk` script in memory (`-` for stdin) | `stak run app.sk -- arg1 arg2` |
| `stak build <file>` | Emit a standalone Python 3 script (`-o <out.py>` or `-` for stdout) | `stak build app.sk -o app.py` |
| `stak check <file>` | Lex, parse, and statically validate without executing | `stak check app.sk` |
| `stak repl` | Start the interactive REPL with live stack preview | `stak repl` |
| `stak fmt-ast <file>` | Parse a `.sk` file and pretty-print its AST | `stak fmt-ast app.sk` |
| `stak lsp` | Start the Language Server Protocol server over stdio | `stak lsp` |

**Useful flags:** `--no-contracts` (skip runtime contract checks on `run`, `build`, `repl`) · `--debug-py` (show raw Python tracebacks on unhandled FFI exceptions) · `--version`.

### Interactive REPL

```text
$ stak repl
Stak v0.1.0 REPL — type '\h' for commands, '\q' or Ctrl-D to exit.
sk> 3 4 +
stack [1]: 7
sk> 5 *
stack [1]: 35
sk> \s
Stack (top last, depth 1):
  [0] int    : 35
```

**REPL meta-commands:** `\s` (inspect full stack) · `\c` (clear stack) · `\w` (list defined words/records/constants/locals) · `\p` (toggle stack preview) · `\h` (help) · `\q` (quit).

---

## VS Code & LSP

Stak includes a first-party, zero-`npm`-dependency VS Code extension in [`editors/vscode-stak/`](editors/vscode-stak/) powered by `stak lsp`:

- **Syntax highlighting** for comments, nested string interpolations, contracts, casing roles, attached sigils, and all 103 operators
- **Live diagnostics** for lex/parse errors, scoping/mutability mistakes, missing `=>` imports, and unknown `MOD.Member` exports
- **Hover docs** for every operator, sigil, implicit variable, and user-defined word (with contracts & leading `;;` doc comments)
- **Mnemonic & symbol autocomplete** — type `dup`, `if`, `map`, `filter`, `readfile`, or `println` to insert the Stak symbol, plus record `.field` and cross-file `MOD.*` completions
- **Go to Definition**, **Document Outline**, snippets, and a `▶` **Run File** button in the editor title bar

### Install Locally

```bash
# 1. Make sure `stak` is installed (pip install -e .)
# 2. Package the VSIX offline (zero npm required)
python3 editors/vscode-stak/scripts/package-vsix.py

# 3. Install into VS Code
code --install-extension editors/vscode-stak/stak-lang-0.1.0.vsix --force
```

See [`editors/vscode-stak/README.md`](editors/vscode-stak/README.md) for settings (`stak.executablePath`, `stak.enableLsp`, `stak.noContracts`, `stak.debugPy`) and snippets.

---

## How Stak Works

### Design Philosophy: "Good Obscurity"

Most cryptic languages sacrifice usability for arbitrary trivia. Stak stays compact and fast to write by encoding meaning in **three predictable contextual rules**:

#### 1. Casing Defines Role

| Style | Role | Examples |
|---|---|---|
| `lowercase` | Lexical locals | `res`, `acc`, `count` |
| `TitleCase` | Words (functions) & record types | `Fact`, `Norm`, `Vec` |
| `UPPER_CASE` | Constants & imported modules | `MAX_N`, `MATH`, `TEXT` |
| `_prefix` | Implicit / contextual variables | `_args`, `_env`, `_cwd`, `_i`, `_err`, `_self` |

#### 2. Attached vs. Spaced Sigils

| Form | Meaning | Example |
|---|---|---|
| `:x` / `::x` / `:=x` | Bind immutable / bind mutable / reassign | `10 ::n  20 :=n` |
| `&Foo` / `@x` | Quote word without calling / invoke quotation | `&Fact  [ 1 + ] @` |
| `^Rec` / `?Rec` | Construct record / type-check record | `3 4 ^Vec  ?Vec` |
| `.f` / `.=f` / `.!f` | Read field / immutable update / mutate field | `v .x` |
| `.m>` / `.m>>` / `.m%>` | Python method call (0-arg / list args / map kwargs) | `{ sq } MATH .sqrt>>` |

#### 3. Type & Quotation Polymorphism

Operators adapt cleanly to operand types instead of multiplying syntax—for example, `/` divides numbers, splits strings, chunks lists, or **folds** a quotation `[ ... ]` over a sequence.

### Transpiler Pipeline

```mermaid
flowchart LR
    A[".sk Source"] --> B["Lexer (7-bit ASCII)"]
    B --> C["Parser (Postfix AST)"]
    C --> D["Static Checker (stak check / LSP)"]
    C --> E["Codegen (Python 3)"]
    E --> F["Runtime & Python FFI (run / build)"]
```

### Cryptic Code, Clear Errors

```text
[ParseError] demo.sk:4:51
  4 | [ .. 1 <= [ ., 1 ] [ .. 1 - Fact * ] ?: ] ( n -- n! ) =: Fact
    |                                                   ^
  Expected slot name in stack-effect contract, got '!'
  Hint: Contract slots are lowercase names ('a', 'n:int'), quotation slots ('[fn]'), or variadic ('*rest').
```

---

## Documentation

| # | Document | What's Inside |
|---:|---|---|
| 0 | **[CHEATSHEET.md](docs/CHEATSHEET.md)** | 1-page printable reference of every literal, sigil, operator, and stdlib digraph |
| 1 | [01-lexical-and-syntax.md](docs/01-lexical-and-syntax.md) | Character set, comments, literals, casing, attached sigils, 103-token catalog, and EBNF grammar |
| 2 | [02-semantics-and-types.md](docs/02-semantics-and-types.md) | Operand stack model, lexical scoping & closures, types, stack-effect contracts, records, and errors |
| 3 | [03-operators-and-stdlib.md](docs/03-operators-and-stdlib.md) | Stack ops, polymorphic operators, combinators, stdlib (`$`, `%`, `/`, `!`), modules, and Python FFI |
| 4 | [04-transpiler-architecture.md](docs/04-transpiler-architecture.md) | Lexer, Parser, AST, Codegen rules, Runtime, source maps, CLI/REPL, and testing architecture |
| 5 | [05-examples-and-cookbook.md](docs/05-examples-and-cookbook.md) | Complete sample programs (FizzBuzz, RPN calc, JSON log analyzer, regex scanner, Python FFI) |
| 6 | [06-editor-and-dx.md](docs/06-editor-and-dx.md) | TextMate grammar spec, semantic color roles, and CLI/REPL UX guidelines |

---

## Development & Testing

```bash
pip install -e ".[dev]"
pytest
```

<details>
<summary><strong>Project Layout</strong></summary>

```text
stak/
├── src/stak/
│   ├── tokens.py         # Token types & catalog of all 103 operators
│   ├── lexer.py          # 7-bit ASCII maximal-munch lexer
│   ├── ast_nodes.py      # Immutable AST nodes + formatter
│   ├── parser.py         # Postfix parser & contract grammar
│   ├── codegen.py        # Python 3 transpiler & static checker
│   ├── runtime.py        # Operand stack, contracts, records, stdlib & FFI
│   ├── loader.py         # Local .sk module resolver (`=>`)
│   ├── errors.py         # Plain-English diagnostics & source spans
│   ├── cli.py            # `stak` CLI entrypoint
│   ├── repl.py           # Interactive REPL with live stack preview
│   ├── docs_catalog.py   # Reference metadata & mnemonics for all operators
│   └── lsp.py            # Zero-dependency JSON-RPC / LSP stdio server
├── editors/vscode-stak/  # VS Code extension, TextMate grammar & offline VSIX packager
├── docs/                 # 1-page cheat sheet & full language specification
└── tests/                # 375+ unit, integration, cookbook & LSP tests
```

</details>
