# 06 — Editor Support, Syntax Highlighting & Developer Experience

In a cryptic pure-ASCII language like **Stak**, **color-coding by syntactic role** dramatically multiplies readability for insiders while keeping the code completely opaque to outsiders. This document provides the ready-to-use **VS Code TextMate grammar**, bracket configuration, and DX standards.

---

## 1. Visual Color-Coding Strategy (Semantic Scopes)

Map Stak's lexical roles onto standard TextMate scopes so *every* existing VS Code / Neovim / Helix theme highlights Stak clearly out of the box:

| Stak Role | Examples | TextMate Scope | Visual Effect (Typical Dark Theme) |
|---|---|---|---|
| Comments | `;; ...`, `;[ ... ;]` | `comment.line.stak` / `comment.block.stak` | Dim gray / italic |
| Numbers | `42`, `-3.14`, `0xFF` | `constant.numeric.stak` | Orange / peach |
| Booleans & Null | `#1`, `#0`, `#_` | `constant.language.stak` | Purple / bold orange |
| Strings & Interpolation | `"hi {x}"`, `'raw'` | `string.quoted.*.stak`, `meta.interpolation.stak` | Green with highlighted `{...}` |
| Local variables | `x`, `nums` | `variable.other.stak` | Default foreground |
| Implicit variables | `_`, `_i`, `_err`, `_args` | `variable.language.stak` | Italic cyan / red |
| Bindings & Mutations | `:x`, `::x`, `:=x`, `:CONST` | `storage.modifier.stak` + `variable.other.stak` | Distinct accent on sigil |
| User Words (Calls) | `FizzLabel`, `VecAdd` | `entity.name.function.stak` | Blue / yellow |
| Constants / Modules | `PI`, `JSON`, `UTILS` | `entity.name.type.stak` | Teal / gold |
| Record Ops | `^Vec`, `?Vec`, `^=` | `support.class.stak` | Bright teal |
| Field / Python Method | `.x`, `.=x`, `.!x`, `.dumps%>` | `variable.other.property.stak` / `support.function.method.stak` | Sky blue |
| Control Flow Combinators | `?:`, `?.`, `@:`, `#:`, `~:`, `?~`, `!:`, `!?`, `!!`, `^!` | `keyword.control.stak` | Magenta / pink |
| Definitions & Imports | `=:`, `^=`, `=>`, `=%` | `keyword.declaration.stak` | Bold magenta |
| Stack Manipulation | `..`, `.,`, `><`, `.^`, `~>`, `<~`, `,.`, `<>` | `keyword.operator.stack.stak` | Muted cyan |
| Explicit Mutating Ops | `!<+`, `!<-`, `!:=`, `!-`, `.!x` | `invalid.deprecated.stak` or `keyword.operator.mutation.stak` | Warm red/amber warning tint |
| Stdlib Domains | `<<`, `$<`, `%<`, `/?`, `!$` | `support.function.builtin.stak` | Cyan / aqua |
| Stack-Effect Contracts | `( a:int -- b:int )` | `meta.contract.stak`, `support.type.stak` | Soft lavender / italic |

---

## 2. VS Code Extension Skeleton

Place in `editors/vscode-stak/`:

```text
editors/vscode-stak/
├── package.json
├── language-configuration.json
└── syntaxes/
    └── stak.tmLanguage.json
```

### 2.1 `package.json`
```json
{
  "name": "stak-lang",
  "displayName": "Stak Language Support",
  "version": "0.1.0",
  "engines": { "vscode": "^1.85.0" },
  "categories": ["Programming Languages"],
  "contributes": {
    "languages": [
      {
        "id": "stak",
        "aliases": ["Stak", "stak"],
        "extensions": [".sk"],
        "configuration": "./language-configuration.json"
      }
    ],
    "grammars": [
      {
        "language": "stak",
        "scopeName": "source.stak",
        "path": "./syntaxes/stak.tmLanguage.json"
      }
    ]
  }
}
```

### 2.2 `language-configuration.json`
```json
{
  "comments": {
    "lineComment": ";;",
    "blockComment": [";[", ";]"]
  },
  "brackets": [
    ["[", "]"],
    ["{", "}"],
    ["(", ")"]
  ],
  "autoClosingPairs": [
    { "open": "[", "close": "]" },
    { "open": "{", "close": "}" },
    { "open": "(", "close": ")" },
    { "open": "\"", "close": "\"", "notIn": ["string"] },
    { "open": "'", "close": "'", "notIn": ["string"] },
    { "open": ";[", "close": ";]" }
  ],
  "surroundingPairs": [
    ["[", "]"],
    ["{", "}"],
    ["(", ")"],
    ["\"", "\""],
    ["'", "'"]
  ]
}
```

### 2.3 `syntaxes/stak.tmLanguage.json`
```json
{
  "$schema": "https://raw.githubusercontent.com/martinring/tmlanguage/master/tmlanguage.json",
  "name": "Stak",
  "scopeName": "source.stak",
  "patterns": [
    { "include": "#comments" },
    { "include": "#strings" },
    { "include": "#contracts" },
    { "include": "#literals" },
    { "include": "#qualified" },
    { "include": "#sigils" },
    { "include": "#operators" },
    { "include": "#identifiers" }
  ],
  "repository": {
    "comments": {
      "patterns": [
        {
          "name": "comment.line.stak",
          "match": ";;.*$"
        },
        {
          "name": "comment.block.stak",
          "begin": ";\\[",
          "end": ";\\]",
          "patterns": [{ "include": "#comments" }]
        }
      ]
    },
    "strings": {
      "patterns": [
        {
          "name": "string.quoted.triple.stak",
          "begin": "\"\"\"",
          "end": "\"\"\"",
          "patterns": [
            { "name": "constant.character.escape.stak", "match": "\\\\[nrt\\\\\"{}]" },
            { "include": "#interpolation" }
          ]
        },
        {
          "name": "string.quoted.double.stak",
          "begin": "\"",
          "end": "\"",
          "patterns": [
            { "name": "constant.character.escape.stak", "match": "\\\\[nrt\\\\\"{}]" },
            { "include": "#interpolation" }
          ]
        },
        {
          "name": "string.quoted.single.raw.stak",
          "begin": "'''",
          "end": "'''",
          "patterns": [
            { "name": "constant.character.escape.stak", "match": "\\\\[\\\\']" }
          ]
        },
        {
          "name": "string.quoted.single.raw.stak",
          "begin": "'",
          "end": "'",
          "patterns": [
            { "name": "constant.character.escape.stak", "match": "\\\\[\\\\']" }
          ]
        }
      ]
    },
    "interpolation": {
      "name": "meta.interpolation.stak",
      "begin": "\\{",
      "end": "\\}",
      "beginCaptures": { "0": { "name": "punctuation.section.interpolation.begin.stak" } },
      "endCaptures": { "0": { "name": "punctuation.section.interpolation.end.stak" } },
      "patterns": [{ "include": "$self" }]
    },
    "contracts": {
      "name": "meta.contract.stak",
      "begin": "\\(",
      "end": "\\)",
      "beginCaptures": { "0": { "name": "punctuation.definition.contract.begin.stak" } },
      "endCaptures": { "0": { "name": "punctuation.definition.contract.end.stak" } },
      "patterns": [
        { "name": "keyword.operator.contract.stak", "match": "--" },
        {
          "match": ":([A-Z][a-zA-Z0-9_]*|int|float|num|str|bool|null|list|map|quot|any)\\b",
          "captures": { "1": { "name": "support.type.stak" } }
        },
        { "name": "variable.parameter.stak", "match": "\\*?[a-z_][a-zA-Z0-9_]*" }
      ]
    },
    "literals": {
      "patterns": [
        { "name": "constant.language.stak", "match": "(?<=\\s|^|[\\[\\{\\(])(?:#1|#0|#_)(?=\\s|$|[\\]\\}\\)])" },
        { "name": "constant.numeric.hex.stak", "match": "(?<=\\s|^|[\\[\\{\\(])-?0x[0-9a-fA-F][0-9a-fA-F_]*" },
        { "name": "constant.numeric.bin.stak", "match": "(?<=\\s|^|[\\[\\{\\(])-?0b[01][01_]*" },
        { "name": "constant.numeric.oct.stak", "match": "(?<=\\s|^|[\\[\\{\\(])-?0o[0-7][0-7_]*" },
        { "name": "constant.numeric.float.stak", "match": "(?<=\\s|^|[\\[\\{\\(])-?[0-9][0-9_]*\\.[0-9][0-9_]*(?:[eE][+-]?[0-9][0-9_]*)?" },
        { "name": "constant.numeric.int.stak", "match": "(?<=\\s|^|[\\[\\{\\(])-?[0-9][0-9_]*(?:[eE][+-]?[0-9][0-9_]*)?" }
      ]
    },
    "qualified": {
      "patterns": [
        {
          "match": "\\b([A-Z][A-Z0-9_]*)\\.([&^?]?)([A-Z][a-zA-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "entity.name.type.module.stak" },
            "2": { "name": "storage.modifier.stak" },
            "3": { "name": "entity.name.function.stak" }
          }
        },
        {
          "match": "\\b([A-Z][A-Z0-9_]*)\\.([A-Z][A-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "entity.name.type.module.stak" },
            "2": { "name": "constant.other.stak" }
          }
        }
      ]
    },
    "sigils": {
      "patterns": [
        { "name": "storage.modifier.destruct.stak", "match": ":(?:%\\{|\\{)" },
        {
          "match": "(::|:=|:)([a-z_][a-zA-Z0-9_]*|[A-Z][A-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "storage.modifier.binding.stak" },
            "2": { "name": "variable.other.binding.stak" }
          }
        },
        {
          "match": "([&@])([a-zA-Z_][a-zA-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "keyword.operator.ref.stak" },
            "2": { "name": "entity.name.function.stak" }
          }
        },
        {
          "match": "([\\^?])([A-Z][a-zA-Z0-9_]*[a-z][a-zA-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "keyword.operator.record.stak" },
            "2": { "name": "support.class.record.stak" }
          }
        },
        {
          "match": "\\.([a-zA-Z_][a-zA-Z0-9_]*)(%>|>>|>)",
          "captures": {
            "1": { "name": "support.function.method.stak" },
            "2": { "name": "keyword.operator.ffi.stak" }
          }
        },
        {
          "match": "(\\.!|\\.=|\\.)([a-zA-Z_][a-zA-Z0-9_]*)\\b",
          "captures": {
            "1": { "name": "keyword.operator.attr.stak" },
            "2": { "name": "variable.other.property.stak" }
          }
        }
      ]
    },
    "operators": {
      "patterns": [
        { "name": "keyword.declaration.stak", "match": "(?<=\\s|^)(?:=:|\\^=|=>|=%)(?=\\s|$)" },
        { "name": "keyword.control.stak", "match": "(?<=\\s|^)(?:\\?:|\\?\\.|\\?!|@:|#:|~:|\\?~|!:|\\|>|<\\||\\|:|!\\?|!!|\\^!|@)(?=\\s|$|[\\]\\}])" },
        { "name": "keyword.operator.mutation.stak", "match": "(?<=\\s|^)(?:!<\\+|!<-|!:=|!-)(?=\\s|$|[\\]\\}])" },
        { "name": "support.function.builtin.stak", "match": "(?<=\\s|^)(?:<<|<\\.|<!|\\?>p|\\?>|\\$<|\\$>>|\\$>|\\%<|\\%>>|\\%>|\\$\\?|\\$\\*|\\$\\+|\\$-|\\$/|/\\?|/\\$|/~|/\\||!\\$\\?|!\\$|!#|!~|@%>|@>)(?=\\s|$|[\\]\\}])" },
        { "name": "keyword.operator.stack.stak", "match": "(?<=\\s|^)(?:\\.\\.2|\\.,2|\\.\\.|\\.,|><|\\.\\^|~>|<~|,\\.|<>|#\\?)(?=\\s|$|[\\]\\}])" },
        { "name": "keyword.operator.stak", "match": "(?<=\\s|^)(?:\\.\\.>|\\.\\.=|\\*\\*|//|==|!=|<=|>=|&&|\\|\\||\\?\\?t|\\?\\?|~=|~-|~\\||~\\^|~_|~/|\\+\\+|<\\+|\\+>|\\^<|\\^>|%-|%\\+|%:|\\$:|>i|>f|>s|>b|>l|>m|[+\\-*/%<>!#$])(?=\\s|$|[\\]\\}])" }
      ]
    },
    "identifiers": {
      "patterns": [
        { "name": "variable.language.implicit.stak", "match": "\\b_[a-zA-Z0-9_]*\\b" },
        { "name": "entity.name.type.constant.stak", "match": "\\b[A-Z][A-Z0-9_]*\\b" },
        { "name": "entity.name.function.word.stak", "match": "\\b[A-Z][a-zA-Z0-9_]*[a-z][a-zA-Z0-9_]*\\b" },
        { "name": "variable.other.local.stak", "match": "\\b[a-z][a-zA-Z0-9_]*\\b" }
      ]
    }
  }
}
```

---

## 3. Diagnostic & Ergonomics Standards

To keep Stak genuinely pleasant to code in every day:

1. **Always Point to `.sk`, Never Generated `.py`:** Every runtime error must show the `.sk` file, line, column, exact source snippet with caret `^`, plain-English explanation, actionable hint, and top-10 operand stack preview.
2. **Helpful Lexer Hints for English/Python Muscle Memory:**
   - Bare `,` → `"Stak uses whitespace, not commas (did you mean '.,' to drop or ',.' to nip?)"`
   - Bare `:` + space → `"Attached binding sigils take no space: write ':name' instead of ': name'"`
   - `true` / `false` / `null` used as undefined local → `"Undefined local 'true'. Did you mean '#1' (true), '#0' (false), or '#_' (null)?"`
   - `if` / `def` / `while` used as undefined local → `"Undefined local 'if'. Stak has no English keywords — use '?:' (if/else), '=:' (define), '@:' (while)."`
3. **Contract Diff Formatting:** When `( a b -- c )` fails at runtime, print both the declared contract and the actual stack depth/types before and after the call so stack bugs take seconds to fix.
