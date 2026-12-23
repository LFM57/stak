"""Tests for Stak docs catalog, LSP static analyzer, JSON-RPC stdio server, and VS Code extension."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from stak.docs_catalog import (
    IMPLICIT_DOCS,
    LITERAL_DOCS,
    OPERATOR_DOCS,
    SIGIL_DOCS,
    format_implicit_hover,
    format_literal_hover,
    format_operator_hover,
    format_sigil_hover,
    get_operator_doc,
    search_mnemonics,
)
from stak.lsp import (
    LspServer,
    analyze_document,
    get_completions,
    get_definition,
    get_document_symbols,
    get_hover,
    path_to_uri,
    read_lsp_message,
    uri_to_path,
    write_lsp_message,
)
from stak.tokens import ALL_OPERATORS, OPERATOR_GROUPS

REPO_ROOT = Path(__file__).resolve().parent.parent
EXT_DIR = REPO_ROOT / "editors" / "vscode-stak"


# ---------------------------------------------------------------------------
# Helpers for LSP JSON-RPC Framing
# ---------------------------------------------------------------------------


def _encode_messages(*messages: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    for msg in messages:
        write_lsp_message(buf, msg)
    return buf.getvalue()


def _decode_all_messages(raw: bytes) -> list[dict[str, Any]]:
    buf = io.BytesIO(raw)
    out: list[dict[str, Any]] = []
    while True:
        msg = read_lsp_message(buf)
        if msg is None:
            break
        out.append(msg)
    return out


# ---------------------------------------------------------------------------
# 1. Docs Catalog Completeness & Mnemonic Search
# ---------------------------------------------------------------------------


def test_operator_catalog_matches_all_103_operators() -> None:
    assert len(ALL_OPERATORS) == 103
    assert set(OPERATOR_DOCS.keys()) == ALL_OPERATORS

    expected_category = {
        op: group for group, ops in OPERATOR_GROUPS.items() for op in ops
    }
    for op, doc in OPERATOR_DOCS.items():
        assert doc.symbol == op
        assert doc.category == expected_category[op]
        assert doc.name.strip()
        assert doc.effect.strip()
        assert doc.summary.strip()
        assert doc.details.strip()
        assert doc.example.strip()
        rendered = format_operator_hover(doc)
        assert op in rendered
        assert doc.effect in rendered


def test_implicits_literals_and_sigils_catalog() -> None:
    for name in ("_args", "_env", "_cwd", "_i", "_err", "_self", "_"):
        assert name in IMPLICIT_DOCS
        assert name in format_implicit_hover(IMPLICIT_DOCS[name])

    for lex in ("#1", "#0", "#_"):
        assert lex in LITERAL_DOCS
        assert lex in format_literal_hover(LITERAL_DOCS[lex])

    assert len(SIGIL_DOCS) >= 14
    for key, sdoc in SIGIL_DOCS.items():
        assert sdoc.summary
        assert sdoc.name in format_sigil_hover(sdoc)


@pytest.mark.parametrize(
    ("query", "expected_symbol"),
    [
        ("dup", ".."),
        ("swap", "><"),
        ("if", "?:"),
        ("while", "@:"),
        ("map", "~:"),
        ("filter", "?~"),
        ("each", "!:"),
        ("fold", "/"),
        ("println", "<<"),
        ("readfile", "$<"),
        ("jsonparse", "%<"),
        ("regex", "/?"),
        ("shell", "!$"),
        ("try", "!?"),
        ("return", "^!"),
    ],
)
def test_mnemonic_search_finds_expected_operator(query: str, expected_symbol: str) -> None:
    results = search_mnemonics(query)
    symbols = [doc.symbol for doc in results]
    assert expected_symbol in symbols


# ---------------------------------------------------------------------------
# 2. Diagnostics
# ---------------------------------------------------------------------------


def test_diagnostics_clean_program() -> None:
    src = """\
;; Double an integer.
[ 2 * ] ( n:int -- res:int ) =: Double
21 Double <<
"""
    idx = analyze_document(src, "<test>")
    assert idx.diagnostics == []


def test_diagnostics_lex_parse_and_static_errors() -> None:
    # Lex error (bare comma)
    lex_idx = analyze_document("1, 2 +", "<lex>")
    assert len(lex_idx.diagnostics) == 1
    assert lex_idx.diagnostics[0]["code"] == "LexError"
    assert "Hint:" in lex_idx.diagnostics[0]["message"]

    # Parse error (unterminated quotation)
    parse_idx = analyze_document("[ 1 2 +", "<parse>")
    assert len(parse_idx.diagnostics) == 1
    assert parse_idx.diagnostics[0]["code"] == "ParseError"

    # Static scoping + mutability + top-level ^!
    static_src = """\
10 :x
20 :=x
missing_var <<
^!
"""
    st_idx = analyze_document(static_src, "<static>")
    codes = [d["code"] for d in st_idx.diagnostics]
    assert "StakMutabilityError" in codes
    assert "StakNameError" in codes
    assert "StakRuntimeError" in codes


def test_diagnostics_missing_import_and_unknown_export(tmp_path: Path) -> None:
    lib = tmp_path / "lib.sk"
    lib.write_text(
        '[ 2 * ] ( n:int -- r:int ) =: Double\n100 :LIMIT\n{ "x" "y" } ^= Vec\n',
        encoding="utf-8",
    )
    main_file = tmp_path / "main.sk"
    main_src = """\
"./lib.sk" => LIB
"./missing.sk" => MISS
5 LIB.Double <<
LIB.NoWord
LIB.NO_CONST <<
1 2 LIB.^NoRec
"""
    main_file.write_text(main_src, encoding="utf-8")
    idx = analyze_document(main_src, str(main_file))
    messages = [d["message"] for d in idx.diagnostics]
    assert any("missing.sk" in m for m in messages)
    assert any("does not export word 'NoWord'" in m for m in messages)
    assert any("does not export constant 'NO_CONST'" in m for m in messages)
    assert any("does not export record 'NoRec'" in m for m in messages)


# ---------------------------------------------------------------------------
# 3. Hover Documentation
# ---------------------------------------------------------------------------


def test_hover_operators_literals_implicits_and_user_symbols() -> None:
    src = """\
;; Compute the square of a number.
;; Uses dup and multiply.
[ .. * ] ( n:num -- sq:num ) =: Square

;; A 2D vector.
{ "x" "y" } ^= Vec

42 :ANSWER
0 ::counter
1 2 ^Vec :v
v .x <<
5 Square <<
#1 _args <<
"""
    idx = analyze_document(src, "<hover>")

    # Hover `..` on line 2 (0-based)
    h_dup = get_hover(idx, 2, 2)
    assert h_dup is not None
    assert "dup" in h_dup["contents"]["value"]
    assert "( a -- a a )" in h_dup["contents"]["value"]

    # Hover `Square` call on line 11
    h_word = get_hover(idx, 11, 3)
    assert h_word is not None
    val = h_word["contents"]["value"]
    assert "Square" in val
    assert "( n:num -- sq:num )" in val
    assert "Compute the square of a number." in val
    assert "Uses dup and multiply." in val

    # Hover `^Vec` on line 9
    h_rec = get_hover(idx, 9, 5)
    assert h_rec is not None
    assert "A 2D vector." in h_rec["contents"]["value"]
    assert '"x" "y"' in h_rec["contents"]["value"]

    # Hover `.x` on line 10
    h_attr = get_hover(idx, 10, 3)
    assert h_attr is not None
    assert "Vec" in h_attr["contents"]["value"]

    # Hover `#1` and `_args` on line 12
    h_true = get_hover(idx, 12, 0)
    assert h_true is not None
    assert "true" in h_true["contents"]["value"]
    h_args = get_hover(idx, 12, 4)
    assert h_args is not None
    assert "CLI arguments" in h_args["contents"]["value"]


def test_hover_inside_interpolation_and_cross_file_module(tmp_path: Path) -> None:
    mod = tmp_path / "math_utils.sk"
    mod.write_text(
        ";; Triple an integer.\n[ 3 * ] ( n:int -- r:int ) =: Triple\n3.14 :PI\n",
        encoding="utf-8",
    )
    main = tmp_path / "app.sk"
    src = '"./math_utils.sk" => M\n"res={7 M.Triple}" <<\nM.PI <<\n'
    main.write_text(src, encoding="utf-8")

    idx = analyze_document(src, str(main))
    # Hover `M.Triple` inside string interpolation on line 1
    col = src.splitlines()[1].index("M.Triple") + 3
    h_qual = get_hover(idx, 1, col)
    assert h_qual is not None
    assert "Triple an integer." in h_qual["contents"]["value"]
    assert "( n:int -- r:int )" in h_qual["contents"]["value"]

    # Hover `M.PI` on line 2
    h_pi = get_hover(idx, 2, 2)
    assert h_pi is not None
    assert "PI" in h_pi["contents"]["value"]


# ---------------------------------------------------------------------------
# 4. Autocomplete
# ---------------------------------------------------------------------------


def test_completion_mnemonics_locals_mutables_and_fields() -> None:
    src = """\
{ "host" "port" } ^= Config
[ .. * ] ( n:num -- sq:num ) =: Square
10 :immut_x
0 ::mut_count
"""
    # Mnemonic search: `dup` -> `..`
    idx_dup = analyze_document(src + "dup", "<comp>")
    items_dup = get_completions(idx_dup, 4, 3)
    dup_match = [i for i in items_dup if i["textEdit"]["newText"] == ".."]
    assert dup_match
    assert dup_match[0]["textEdit"]["range"]["start"] == {"line": 4, "character": 0}
    assert dup_match[0]["textEdit"]["range"]["end"] == {"line": 4, "character": 3}

    # Mnemonic search: `println` -> `<<`
    idx_pr = analyze_document(src + "println", "<comp>")
    items_pr = get_completions(idx_pr, 4, 7)
    assert any(i["textEdit"]["newText"] == "<<" for i in items_pr)

    # Mnemonic search: `true` -> `#1`
    idx_tr = analyze_document(src + "true", "<comp>")
    items_tr = get_completions(idx_tr, 4, 4)
    assert any(i["textEdit"]["newText"] == "#1" for i in items_tr)

    # Mutable reassignment `:=` suggests `mut_count` and NOT `immut_x`
    idx_mut = analyze_document(src + ":=m", "<comp>")
    items_mut = get_completions(idx_mut, 4, 3)
    labels_mut = [i["textEdit"]["newText"] for i in items_mut]
    assert ":=mut_count" in labels_mut
    assert ":=immut_x" not in labels_mut

    # Record field completion `.` even when standalone `.` causes a lex error
    idx_field = analyze_document(src + "cfg .", "<comp>")
    items_field = get_completions(idx_field, 4, 5)
    field_texts = [i["textEdit"]["newText"] for i in items_field]
    assert ".host" in field_texts
    assert ".port" in field_texts

    # Copy-set `.=h` completion
    idx_set = analyze_document(src + "cfg .=h", "<comp>")
    items_set = get_completions(idx_set, 4, 7)
    assert [i["textEdit"]["newText"] for i in items_set] == [".=host"]


def test_completion_qualified_module_exports_even_when_incomplete(tmp_path: Path) -> None:
    mod = tmp_path / "geo.sk"
    mod.write_text(
        '[ 2 * ] ( r:num -- d:num ) =: Diam\n3.14 :PI\n{ "x" "y" } ^= Point\n',
        encoding="utf-8",
    )
    main = tmp_path / "main.sk"
    # Dangling `GEO.` fails to lex/parse, yet fallback scanner resolves `GEO`!
    src = '"./geo.sk" => GEO\nGEO.'
    main.write_text(src, encoding="utf-8")

    idx = analyze_document(src, str(main))
    items = get_completions(idx, 1, 4)
    inserts = {i["textEdit"]["newText"] for i in items}
    assert "Diam" in inserts
    assert "PI" in inserts
    assert "^Point" in inserts
    # Ensure textEdit replaces only after `GEO.`
    for item in items:
        assert item["textEdit"]["range"]["start"] == {"line": 1, "character": 4}


# ---------------------------------------------------------------------------
# 5. Go to Definition & Document Outline
# ---------------------------------------------------------------------------


def test_definition_local_word_record_and_cross_file(tmp_path: Path) -> None:
    lib = tmp_path / "utils.sk"
    lib.write_text(
        ';; Double\n[ 2 * ] =: Double\n{ "a" "b" } ^= Pair\n99 :MAX\n',
        encoding="utf-8",
    )
    main = tmp_path / "main.sk"
    src = """\
"./utils.sk" => UTILS
{ "x" "y" } ^= Vec
[ :v v .x ] ( v:Vec -- x:num ) =: GetX
10 :val
val 20 ^Vec GetX <<
5 UTILS.Double <<
UTILS.MAX <<
1 2 UTILS.^Pair <<
"""
    main.write_text(src, encoding="utf-8")
    idx = analyze_document(src, str(main))

    # Jump to local `val` (line 4, col 0) -> line 3 (`:val`)
    loc_val = get_definition(idx, 4, 1)
    assert loc_val is not None
    assert loc_val["uri"] == path_to_uri(str(main))
    assert loc_val["range"]["start"]["line"] == 3

    # Jump to `^Vec` (line 4) -> line 1 (`Vec`)
    loc_vec = get_definition(idx, 4, src.splitlines()[4].index("^Vec") + 1)
    assert loc_vec is not None
    assert loc_vec["range"]["start"]["line"] == 1

    # Jump to `GetX` (line 4) -> line 2 (`GetX`)
    loc_getx = get_definition(idx, 4, src.splitlines()[4].index("GetX") + 1)
    assert loc_getx is not None
    assert loc_getx["range"]["start"]["line"] == 2

    # Jump to cross-file `UTILS.Double` (line 5) -> utils.sk line 1
    loc_dbl = get_definition(idx, 5, src.splitlines()[5].index("UTILS.Double") + 6)
    assert loc_dbl is not None
    assert loc_dbl["uri"] == path_to_uri(str(lib))
    assert loc_dbl["range"]["start"]["line"] == 1

    # Jump to cross-file `UTILS.^Pair` (line 7) -> utils.sk line 2
    loc_pair = get_definition(idx, 7, src.splitlines()[7].index("UTILS.^Pair") + 6)
    assert loc_pair is not None
    assert loc_pair["uri"] == path_to_uri(str(lib))
    assert loc_pair["range"]["start"]["line"] == 2

    # Jump to import path `"./utils.sk"` -> utils.sk line 0
    loc_imp = get_definition(idx, 0, 3)
    assert loc_imp is not None
    assert loc_imp["uri"] == path_to_uri(str(lib))


def test_document_symbols_hierarchy() -> None:
    src = """\
"json" =% JSON
{ "x" "y" } ^= Vec
3.14 :PI
[
  [ 1 + ] =: Inner
  :n n Inner
] ( n:int -- r:int ) =: Outer
"""
    idx = analyze_document(src, "<outline>")
    syms = get_document_symbols(idx)
    names = [s["name"] for s in syms]
    assert names == ["JSON", "Vec", "PI", "Outer"]

    vec_sym = syms[1]
    assert [c["name"] for c in vec_sym["children"]] == ["x", "y"]

    outer_sym = syms[3]
    assert outer_sym["detail"] == "( n:int -- r:int )"
    assert [c["name"] for c in outer_sym["children"]] == ["Inner", "n"]


# ---------------------------------------------------------------------------
# 6. Full LSP Stdio Server Protocol (In-Process & Real Subprocess)
# ---------------------------------------------------------------------------


def test_lsp_server_in_process_session(tmp_path: Path) -> None:
    doc_path = tmp_path / "demo.sk"
    doc_uri = path_to_uri(str(doc_path))
    text = ";; Square a number\n[ .. * ] ( n:num -- sq:num ) =: Square\n5 Square <<\n"

    req_bytes = _encode_messages(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"processId": 1, "rootUri": None}},
        {"jsonrpc": "2.0", "method": "initialized", "params": {}},
        {
            "jsonrpc": "2.0",
            "method": "textDocument/didOpen",
            "params": {"textDocument": {"uri": doc_uri, "languageId": "stak", "version": 1, "text": text}},
        },
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "textDocument/hover",
            "params": {"textDocument": {"uri": doc_uri}, "position": {"line": 2, "character": 3}},
        },
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "textDocument/definition",
            "params": {"textDocument": {"uri": doc_uri}, "position": {"line": 2, "character": 3}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "textDocument/documentSymbol",
            "params": {"textDocument": {"uri": doc_uri}},
        },
        {
            "jsonrpc": "2.0",
            "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": doc_uri, "version": 2},
                "contentChanges": [{"text": text + "unknown_var <<\n"}],
            },
        },
        {"jsonrpc": "2.0", "id": 5, "method": "shutdown", "params": None},
        {"jsonrpc": "2.0", "method": "exit", "params": None},
    )

    out_buf = io.BytesIO()
    server = LspServer(in_stream=io.BytesIO(req_bytes), out_stream=out_buf)
    rc = server.serve_forever()
    assert rc == 0

    responses = _decode_all_messages(out_buf.getvalue())
    by_id = {m["id"]: m for m in responses if "id" in m}
    diags = [m["params"] for m in responses if m.get("method") == "textDocument/publishDiagnostics"]

    # initialize
    assert by_id[1]["result"]["serverInfo"]["name"] == "stak-lsp"
    assert by_id[1]["result"]["capabilities"]["hoverProvider"] is True

    # hover
    assert "Square a number" in by_id[2]["result"]["contents"]["value"]

    # definition
    assert by_id[3]["result"]["uri"] == doc_uri
    assert by_id[3]["result"]["range"]["start"]["line"] == 1

    # outline
    assert [s["name"] for s in by_id[4]["result"]] == ["Square"]

    # diagnostics: first clean, then error on unknown_var
    assert len(diags) == 2
    assert diags[0]["diagnostics"] == []
    assert len(diags[1]["diagnostics"]) == 1
    assert diags[1]["diagnostics"][0]["code"] == "StakNameError"

    # shutdown
    assert by_id[5]["result"] is None


def test_lsp_subprocess_cli_roundtrip() -> None:
    payload = _encode_messages(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": None},
        {"jsonrpc": "2.0", "method": "exit", "params": None},
    )
    proc = subprocess.run(
        [sys.executable, "-m", "stak", "lsp"],
        input=payload,
        capture_output=True,
        timeout=10,
        check=True,
    )
    msgs = _decode_all_messages(proc.stdout)
    assert len(msgs) == 2
    assert msgs[0]["id"] == 1
    assert msgs[0]["result"]["serverInfo"]["name"] == "stak-lsp"
    assert msgs[1]["id"] == 2
    assert msgs[1]["result"] is None


# ---------------------------------------------------------------------------
# 7. VS Code Extension Files, Syntax Check, Packaging & Node Client E2E
# ---------------------------------------------------------------------------


def test_vscode_extension_manifests_and_vsix_packaging(tmp_path: Path) -> None:
    # Validate all JSON artifacts
    for rel in (
        "package.json",
        "language-configuration.json",
        "syntaxes/stak.tmLanguage.json",
        "snippets/stak.json",
    ):
        data = json.loads((EXT_DIR / rel).read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    pkg = json.loads((EXT_DIR / "package.json").read_text(encoding="utf-8"))
    cmd_ids = {c["command"] for c in pkg["contributes"]["commands"]}
    assert {"stak.runFile", "stak.checkFile", "stak.buildFile", "stak.openRepl", "stak.restartServer"} <= cmd_ids

    # Package VSIX into tmp_path via scripts/package-vsix.py
    spec = importlib.util.spec_from_file_location(
        "package_vsix", EXT_DIR / "scripts" / "package-vsix.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    vsix_out = tmp_path / "stak-test.vsix"
    packaged = mod.package_vsix(EXT_DIR, vsix_out)
    assert packaged == vsix_out
    assert vsix_out.is_file()

    with zipfile.ZipFile(vsix_out, "r") as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "extension.vsixmanifest" in names
        assert "extension/package.json" in names
        assert "extension/extension.js" in names
        assert "extension/syntaxes/stak.tmLanguage.json" in names
        assert "extension/snippets/stak.json" in names
        assert "extension/language-configuration.json" in names
        manifest = zf.read("extension.vsixmanifest").decode("utf-8")
        assert 'Id="stak-lang"' in manifest
        assert 'Microsoft.VisualStudio.Code' in manifest


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_vscode_extension_js_syntax_and_live_lsp_client(tmp_path: Path) -> None:
    ext_js = EXT_DIR / "extension.js"

    # 1. Syntax check via `node --check`
    res = subprocess.run(["node", "--check", str(ext_js)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr

    # 2. Live integration test: mock `vscode` module, launch StakLspClient against real `python3 -m stak lsp`
    harness = tmp_path / "test_client.js"
    harness.write_text(
        f"""\
const Module = require("module");
const origLoad = Module._load;
const diagStore = new Map();

class Position {{ constructor(l, c) {{ this.line = l; this.character = c; }} }}
class Range {{ constructor(s, e) {{ this.start = s; this.end = e; }} }}
class Diagnostic {{ constructor(r, m, s) {{ this.range = r; this.message = m; this.severity = s; }} }}

const mockVscode = {{
  Position,
  Range,
  Diagnostic,
  DiagnosticSeverity: {{ Error: 0, Warning: 1, Information: 2, Hint: 3 }},
  CompletionItemKind: {{ Text: 0, Method: 1, Function: 2, Field: 4, Variable: 5, Module: 8, Value: 11, Keyword: 13, Constant: 20, Struct: 21, Operator: 23 }},
  SymbolKind: {{ Module: 1, Field: 7, Function: 11, Variable: 12, Constant: 13, Struct: 22 }},
  Uri: {{ parse: (s) => ({{ toString: () => s, fsPath: s.replace(/^file:\\/\\//, "") }}) }},
  workspace: {{
    workspaceFolders: [],
    textDocuments: [],
    getConfiguration: () => ({{
      get: (k, def) => (k === "executablePath" ? {json.dumps(sys.executable + " -m stak")} : def),
    }}),
  }},
  window: {{
    showErrorMessage: (m) => {{ throw new Error("Unexpected error toast: " + m); }},
  }},
}};

Module._load = function (request, parent, isMain) {{
  if (request === "vscode") return mockVscode;
  return origLoad.apply(this, arguments);
}};

const {{ StakLspClient }} = require({json.dumps(str(ext_js))});

(async () => {{
  const logs = [];
  const out = {{ appendLine: (s) => logs.push(s) }};
  const diags = {{ set: (uri, list) => diagStore.set(uri.toString(), list) }};
  const client = new StakLspClient(out, diags);
  await client.start();

  const uri = "file:///tmp/stak_e2e_test.sk";
  const doc = {{
    uri: {{ toString: () => uri }},
    languageId: "stak",
    version: 1,
    getText: () => ";; Add one\\n[ 1 + ] ( n:int -- r:int ) =: Inc\\n5 Inc <<\\n",
  }};
  client.didOpen(doc);

  const hover = await client.sendRequest("textDocument/hover", {{
    textDocument: {{ uri }},
    position: {{ line: 2, character: 3 }},
  }});
  if (!hover || !hover.contents || !hover.contents.value.includes("Add one")) {{
    throw new Error("Expected hover doc for Inc, got: " + JSON.stringify(hover));
  }}

  const comp = await client.sendRequest("textDocument/completion", {{
    textDocument: {{ uri }},
    position: {{ line: 3, character: 0 }},
  }});
  if (!comp || !Array.isArray(comp.items) || comp.items.length < 100) {{
    throw new Error("Expected full operator + symbol completions, got: " + JSON.stringify(comp));
  }}

  await client.stop();
  console.log("OK");
  process.exit(0);
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
""",
        encoding="utf-8",
    )

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    run = subprocess.run(
        ["node", str(harness)],
        capture_output=True,
        text=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert run.returncode == 0, f"stdout={run.stdout}\nstderr={run.stderr}"
    assert "OK" in run.stdout
