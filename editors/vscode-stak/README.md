# Stak Language Support for VS Code

Official VS Code extension for **Stak (`.sk`)** — an ASCII-only, postfix, stack-based scripting language transpiled to Python 3.

Zero `npm` dependencies: the extension ships a lightweight Node.js JSON-RPC client wired directly to `stak lsp`.

## Features

- **Rich Syntax Highlighting (`syntaxes/stak.tmLanguage.json`):** Distinct scopes for comments (`;;`, nested `;[ ... ;]`), strings & nested `{expr}` interpolations, stack-effect contracts `( a:int -- b:int )`, hash literals (`#1`, `#0`, `#_`), case-based identifiers, attached sigils (`:x`, `::x`, `:=x`, `^Vec`, `.x`, `.dumps%>`), qualified module access (`MOD.Word`), and all 103 operators.
- **Language Server (`stak lsp`):**
  - **Live Diagnostics:** Real-time squiggles and plain-English hints for `LexError`, `ParseError`, scoping/mutability errors, missing `=>` imports, and unknown `MOD.Member` exports.
  - **Hover Documentation:** Hover any of the 103 operators, attached sigils, implicit variables (`_args`, `_env`, `_cwd`, `_i`, `_err`, `_self`), or user-defined words (showing stack-effect contracts and leading `;;` doc comments), records (field lists), constants, and imported `MOD.*` exports.
  - **Mnemonic & Symbol Autocomplete:** Type English mnemonics like `dup`, `println`, `if`, `filter`, `map`, `fold`, `readfile`, `true`, `null` to insert the corresponding Stak symbol (`..`, `<<`, `?:`, `?~`, `~:`, `/`, `$<`, `#1`, `#_`). Also completes in-scope locals/words/records/constants, record `.field` accessors, and cross-file `MOD.*` module exports.
  - **Go to Definition & Document Outline:** Jump to local/word/record/constant definitions and across `=>` local module imports; browse words, records, fields, imports, and constants in the Outline panel.
- **Snippets:** `word`, `wordc`, `rec`, `if`, `when`, `unless`, `while`, `repeat`, `map`, `filter`, `each`, `fold`, `try`, `imp`, `pyimp`, `pycall`, `pycallkw`.
- **Editor Commands & Play Button:**
  - **Stak: Run File** (`▶` button in the editor title bar)
  - **Stak: Check File** (`stak check`)
  - **Stak: Build Python** (`stak build` with one-click open of generated `.py`)
  - **Stak: Open Stak REPL** (`stak repl`)
  - **Stak: Restart Language Server**

## Settings

| Setting | Default | Description |
|---|---|---|
| `stak.executablePath` | `"stak"` | Path or command to launch the Stak CLI (e.g. `stak`, `~/.local/bin/stak`, or `python3 -m stak`). |
| `stak.enableLsp` | `true` | Enable the Stak Language Server (`stak lsp`). |
| `stak.noContracts` | `false` | Pass `--no-contracts` to `stak run` and `stak build`. |
| `stak.debugPy` | `false` | Pass `--debug-py` to `stak run` and `stak repl`. |

## Packaging & Installing Locally

1. Ensure the `stak` package is installed (`pip install -e .` from the repo root).
2. Package the `.vsix` archive offline:
   ```bash
   python3 editors/vscode-stak/scripts/package-vsix.py
   ```
3. Install into VS Code:
   ```bash
   code --install-extension editors/vscode-stak/stak-lang-0.1.0.vsix --force
   ```
