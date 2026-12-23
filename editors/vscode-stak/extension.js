"use strict";

const cp = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const vscode = require("vscode");

const TRIGGER_CHARS = [".", ":", "&", "@", "^", "?", "$", "%", "/", "!", "<", ">", "~", "|", "#"];

/**
 * Resolve the configured `stak` executable into `{ command, prefixArgs }`.
 */
function resolveStakCommand() {
  const cfg = vscode.workspace.getConfiguration("stak");
  const raw = (cfg.get("executablePath") || "stak").trim();

  if (raw.includes(" ")) {
    const parts = raw.split(/\s+/).filter(Boolean);
    return { command: parts[0], prefixArgs: parts.slice(1) };
  }

  if (raw !== "stak") {
    return { command: raw, prefixArgs: [] };
  }

  // Search PATH first
  const pathDirs = (process.env.PATH || "").split(path.delimiter).filter(Boolean);
  for (const dir of pathDirs) {
    const candidate = path.join(dir, process.platform === "win32" ? "stak.exe" : "stak");
    if (fs.existsSync(candidate)) {
      return { command: candidate, prefixArgs: [] };
    }
  }

  // Fallback: common user install locations (~/.local/bin/stak)
  const localBin = path.join(os.homedir(), ".local", "bin", process.platform === "win32" ? "stak.exe" : "stak");
  if (fs.existsSync(localBin)) {
    return { command: localBin, prefixArgs: [] };
  }

  // Final fallback: invoke via python3 -m stak
  return { command: process.platform === "win32" ? "python" : "python3", prefixArgs: ["-m", "stak"] };
}

function shellQuote(arg) {
  if (/^[a-zA-Z0-9_./:@%+=,-]+$/.test(arg)) {
    return arg;
  }
  return "'" + String(arg).replace(/'/g, "'\\''") + "'";
}

function lspRangeToVsRange(r) {
  return new vscode.Range(
    new vscode.Position(r.start.line, r.start.character),
    new vscode.Position(r.end.line, r.end.character)
  );
}

function lspSeverityToVs(sev) {
  switch (sev) {
    case 1:
      return vscode.DiagnosticSeverity.Error;
    case 2:
      return vscode.DiagnosticSeverity.Warning;
    case 3:
      return vscode.DiagnosticSeverity.Information;
    case 4:
      return vscode.DiagnosticSeverity.Hint;
    default:
      return vscode.DiagnosticSeverity.Error;
  }
}

function lspCompletionKindToVs(kind) {
  const map = {
    1: vscode.CompletionItemKind.Text,
    2: vscode.CompletionItemKind.Method,
    3: vscode.CompletionItemKind.Function,
    4: vscode.CompletionItemKind.Constructor,
    5: vscode.CompletionItemKind.Field,
    6: vscode.CompletionItemKind.Variable,
    7: vscode.CompletionItemKind.Class,
    8: vscode.CompletionItemKind.Interface,
    9: vscode.CompletionItemKind.Module,
    10: vscode.CompletionItemKind.Property,
    12: vscode.CompletionItemKind.Value,
    14: vscode.CompletionItemKind.Keyword,
    15: vscode.CompletionItemKind.Snippet,
    21: vscode.CompletionItemKind.Constant,
    22: vscode.CompletionItemKind.Struct,
    24: vscode.CompletionItemKind.Operator,
  };
  return map[kind] !== undefined ? map[kind] : vscode.CompletionItemKind.Text;
}

function lspSymbolKindToVs(kind) {
  const map = {
    2: vscode.SymbolKind.Module,
    5: vscode.SymbolKind.Class,
    6: vscode.SymbolKind.Method,
    7: vscode.SymbolKind.Property,
    8: vscode.SymbolKind.Field,
    12: vscode.SymbolKind.Function,
    13: vscode.SymbolKind.Variable,
    14: vscode.SymbolKind.Constant,
    23: vscode.SymbolKind.Struct,
  };
  return map[kind] !== undefined ? map[kind] : vscode.SymbolKind.Variable;
}

function convertDocumentSymbol(sym) {
  const ds = new vscode.DocumentSymbol(
    sym.name,
    sym.detail || "",
    lspSymbolKindToVs(sym.kind),
    lspRangeToVsRange(sym.range),
    lspRangeToVsRange(sym.selectionRange)
  );
  if (Array.isArray(sym.children) && sym.children.length > 0) {
    ds.children = sym.children.map(convertDocumentSymbol);
  }
  return ds;
}

/**
 * Zero-dependency JSON-RPC 2.0 stdio client for `stak lsp`.
 */
class StakLspClient {
  constructor(outputChannel, diagnostics) {
    this.output = outputChannel;
    this.diagnostics = diagnostics;
    this.proc = null;
    this.nextId = 1;
    this.pending = new Map();
    this.buffer = Buffer.alloc(0);
    this.readyPromise = null;
    this.disposed = false;
    this.restartCount = 0;
  }

  start() {
    if (this.proc) {
      return this.readyPromise;
    }

    const { command, prefixArgs } = resolveStakCommand();
    const args = [...prefixArgs, "lsp"];
    this.output.appendLine(`[stak-lsp] Starting: ${command} ${args.join(" ")}`);

    const workspaceFolders = vscode.workspace.workspaceFolders || [];
    const cwd = workspaceFolders.length > 0 ? workspaceFolders[0].uri.fsPath : undefined;

    this.buffer = Buffer.alloc(0);
    this.proc = cp.spawn(command, args, {
      cwd,
      stdio: ["pipe", "pipe", "pipe"],
    });

    const proc = this.proc;

    proc.stdout.on("data", (chunk) => this._onStdout(chunk));
    proc.stderr.on("data", (chunk) => {
      this.output.appendLine(`[stak-lsp stderr] ${chunk.toString("utf8").trimEnd()}`);
    });

    proc.on("error", (err) => {
      this.output.appendLine(`[stak-lsp error] Failed to launch '${command}': ${err.message}`);
      this._rejectAll(err);
      if (this.proc === proc) {
        this.proc = null;
      }
      vscode.window.showErrorMessage(
        `Stak Language Server failed to start (${err.message}). Check the 'stak.executablePath' setting.`
      );
    });

    proc.on("exit", (code, signal) => {
      this.output.appendLine(`[stak-lsp] Exited (code=${code}, signal=${signal})`);
      this._rejectAll(new Error(`stak lsp exited (${code})`));
      if (this.proc === proc) {
        this.proc = null;
        this.readyPromise = null;
      }
      if (!this.disposed && code !== 0 && this.restartCount < 2) {
        this.restartCount += 1;
        this.output.appendLine(`[stak-lsp] Attempting automatic restart (${this.restartCount}/2)...`);
        setTimeout(() => {
          if (!this.disposed) {
            this.start().then(() => this.syncOpenDocuments()).catch(() => {});
          }
        }, 500);
      }
    });

    const rootUri = workspaceFolders.length > 0 ? workspaceFolders[0].uri.toString() : null;
    this.readyPromise = this.sendRequest("initialize", {
      processId: process.pid,
      rootUri,
      capabilities: {
        textDocument: {
          hover: { contentFormat: ["markdown", "plaintext"] },
          completion: {
            completionItem: {
              documentationFormat: ["markdown", "plaintext"],
            },
          },
          documentSymbol: { hierarchicalDocumentSymbolSupport: true },
        },
      },
    }).then(() => {
      this.restartCount = 0;
      this.sendNotification("initialized", {});
      this.output.appendLine("[stak-lsp] Initialized.");
    });

    return this.readyPromise;
  }

  async restart() {
    await this.stop();
    this.disposed = false;
    await this.start();
    this.syncOpenDocuments();
  }

  async stop() {
    this.disposed = true;
    const proc = this.proc;
    this.proc = null;
    this.readyPromise = null;
    this._rejectAll(new Error("LSP client stopped"));
    if (proc) {
      try {
        this._writeRaw({ jsonrpc: "2.0", id: this.nextId++, method: "shutdown", params: null }, proc);
        this._writeRaw({ jsonrpc: "2.0", method: "exit", params: null }, proc);
      } catch (_) {
        // Ignore pipe errors during shutdown
      }
      setTimeout(() => {
        if (!proc.killed) {
          try {
            proc.kill();
          } catch (_) {
            // Ignore
          }
        }
      }, 300);
    }
  }

  syncOpenDocuments() {
    for (const doc of vscode.workspace.textDocuments) {
      if (doc.languageId === "stak") {
        this.didOpen(doc);
      }
    }
  }

  didOpen(doc) {
    this.sendNotification("textDocument/didOpen", {
      textDocument: {
        uri: doc.uri.toString(),
        languageId: doc.languageId,
        version: doc.version,
        text: doc.getText(),
      },
    });
  }

  didChange(doc) {
    this.sendNotification("textDocument/didChange", {
      textDocument: {
        uri: doc.uri.toString(),
        version: doc.version,
      },
      contentChanges: [{ text: doc.getText() }],
    });
  }

  didSave(doc) {
    this.sendNotification("textDocument/didSave", {
      textDocument: { uri: doc.uri.toString() },
      text: doc.getText(),
    });
  }

  didClose(doc) {
    this.sendNotification("textDocument/didClose", {
      textDocument: { uri: doc.uri.toString() },
    });
  }

  sendRequest(method, params) {
    if (!this.proc || !this.proc.stdin.writable) {
      return Promise.reject(new Error("stak lsp is not running"));
    }
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`LSP request '${method}' timed out`));
        }
      }, 10000);
      this.pending.set(id, { resolve, reject, timer });
      try {
        this._writeRaw({ jsonrpc: "2.0", id, method, params });
      } catch (err) {
        clearTimeout(timer);
        this.pending.delete(id);
        reject(err);
      }
    });
  }

  sendNotification(method, params) {
    if (!this.proc || !this.proc.stdin.writable) {
      return;
    }
    try {
      this._writeRaw({ jsonrpc: "2.0", method, params });
    } catch (_) {
      // Ignore write failures on shutting down process
    }
  }

  _writeRaw(payload, targetProc) {
    const proc = targetProc || this.proc;
    if (!proc || !proc.stdin || !proc.stdin.writable) {
      return;
    }
    const body = Buffer.from(JSON.stringify(payload), "utf8");
    const header = Buffer.from(`Content-Length: ${body.length}\r\n\r\n`, "ascii");
    proc.stdin.write(Buffer.concat([header, body]));
  }

  _rejectAll(err) {
    for (const [, entry] of this.pending) {
      clearTimeout(entry.timer);
      entry.reject(err);
    }
    this.pending.clear();
  }

  _onStdout(chunk) {
    this.buffer = Buffer.concat([this.buffer, chunk]);
    while (true) {
      const headerEnd = this.buffer.indexOf("\r\n\r\n");
      if (headerEnd === -1) {
        return;
      }
      const headerText = this.buffer.slice(0, headerEnd).toString("ascii");
      const match = /Content-Length:\s*(\d+)/i.exec(headerText);
      if (!match) {
        this.buffer = this.buffer.slice(headerEnd + 4);
        continue;
      }
      const contentLength = parseInt(match[1], 10);
      const bodyStart = headerEnd + 4;
      if (this.buffer.length < bodyStart + contentLength) {
        return;
      }
      const bodyStr = this.buffer.slice(bodyStart, bodyStart + contentLength).toString("utf8");
      this.buffer = this.buffer.slice(bodyStart + contentLength);

      let msg;
      try {
        msg = JSON.parse(bodyStr);
      } catch (err) {
        this.output.appendLine(`[stak-lsp] Malformed JSON from server: ${err.message}`);
        continue;
      }
      this._dispatchMessage(msg);
    }
  }

  _dispatchMessage(msg) {
    if (Object.prototype.hasOwnProperty.call(msg, "id") && !msg.method) {
      const entry = this.pending.get(msg.id);
      if (!entry) {
        return;
      }
      clearTimeout(entry.timer);
      this.pending.delete(msg.id);
      if (msg.error) {
        entry.reject(new Error(msg.error.message || "LSP error"));
      } else {
        entry.resolve(msg.result);
      }
      return;
    }

    if (msg.method === "textDocument/publishDiagnostics" && msg.params) {
      const uri = vscode.Uri.parse(msg.params.uri);
      const diags = (msg.params.diagnostics || []).map((d) => {
        const vd = new vscode.Diagnostic(
          lspRangeToVsRange(d.range),
          d.message,
          lspSeverityToVs(d.severity)
        );
        vd.source = d.source || "stak";
        if (d.code) {
          vd.code = d.code;
        }
        return vd;
      });
      this.diagnostics.set(uri, diags);
    }
  }
}

let lspClient = null;
let sharedTerminal = null;

function getOrCreateTerminal() {
  if (sharedTerminal && sharedTerminal.exitStatus === undefined) {
    return sharedTerminal;
  }
  sharedTerminal = vscode.window.createTerminal("Stak");
  return sharedTerminal;
}

function formatShellCommand(subcommandArgs) {
  const { command, prefixArgs } = resolveStakCommand();
  return [command, ...prefixArgs, ...subcommandArgs].map(shellQuote).join(" ");
}

async function getActiveStakFile() {
  const editor = vscode.window.activeTextEditor;
  if (!editor || editor.document.languageId !== "stak") {
    vscode.window.showWarningMessage("Open a Stak (.sk) file first.");
    return null;
  }
  if (editor.document.isUntitled) {
    vscode.window.showWarningMessage("Save the Stak file to disk first.");
    return null;
  }
  if (editor.document.isDirty) {
    await editor.document.save();
  }
  return editor.document.uri.fsPath;
}

function runStakExec(subcommandArgs, cwd) {
  const { command, prefixArgs } = resolveStakCommand();
  return new Promise((resolve) => {
    cp.execFile(command, [...prefixArgs, ...subcommandArgs], { cwd }, (err, stdout, stderr) => {
      const exitCode = err && typeof err.code === "number" ? err.code : err ? 1 : 0;
      resolve({ exitCode, stdout: stdout || "", stderr: stderr || "", err });
    });
  });
}

function activate(context) {
  const outputChannel = vscode.window.createOutputChannel("Stak");
  const lspOutputChannel = vscode.window.createOutputChannel("Stak Language Server");
  const diagnostics = vscode.languages.createDiagnosticCollection("stak");
  context.subscriptions.push(outputChannel, lspOutputChannel, diagnostics);

  const cfg = vscode.workspace.getConfiguration("stak");
  if (cfg.get("enableLsp", true)) {
    lspClient = new StakLspClient(lspOutputChannel, diagnostics);
    lspClient
      .start()
      .then(() => {
        if (lspClient) {
          lspClient.syncOpenDocuments();
        }
      })
      .catch(() => {});
  }

  // Document lifecycle sync
  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => {
      if (lspClient && doc.languageId === "stak") {
        lspClient.didOpen(doc);
      }
    }),
    vscode.workspace.onDidChangeTextDocument((event) => {
      if (lspClient && event.document.languageId === "stak") {
        lspClient.didChange(event.document);
      }
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      if (lspClient && doc.languageId === "stak") {
        lspClient.didSave(doc);
      }
    }),
    vscode.workspace.onDidCloseTextDocument((doc) => {
      if (lspClient && doc.languageId === "stak") {
        lspClient.didClose(doc);
      }
    }),
    vscode.window.onDidCloseTerminal((term) => {
      if (term === sharedTerminal) {
        sharedTerminal = null;
      }
    })
  );

  const selector = { language: "stak" };

  // Hover provider
  context.subscriptions.push(
    vscode.languages.registerHoverProvider(selector, {
      async provideHover(document, position) {
        if (!lspClient || !lspClient.proc) {
          return null;
        }
        try {
          if (lspClient.readyPromise) {
            await lspClient.readyPromise;
          }
          const res = await lspClient.sendRequest("textDocument/hover", {
            textDocument: { uri: document.uri.toString() },
            position: { line: position.line, character: position.character },
          });
          if (!res || !res.contents) {
            return null;
          }
          const text = typeof res.contents === "string" ? res.contents : res.contents.value || "";
          const md = new vscode.MarkdownString(text);
          md.isTrusted = false;
          const range = res.range ? lspRangeToVsRange(res.range) : undefined;
          return new vscode.Hover(md, range);
        } catch (_) {
          return null;
        }
      },
    })
  );

  // Completion provider
  context.subscriptions.push(
    vscode.languages.registerCompletionItemProvider(
      selector,
      {
        async provideCompletionItems(document, position) {
          if (!lspClient || !lspClient.proc) {
            return null;
          }
          try {
            if (lspClient.readyPromise) {
              await lspClient.readyPromise;
            }
            const res = await lspClient.sendRequest("textDocument/completion", {
              textDocument: { uri: document.uri.toString() },
              position: { line: position.line, character: position.character },
            });
            const rawItems = Array.isArray(res) ? res : res && Array.isArray(res.items) ? res.items : [];
            const items = rawItems.map((raw) => {
              const ci = new vscode.CompletionItem(raw.label, lspCompletionKindToVs(raw.kind));
              if (raw.detail) {
                ci.detail = raw.detail;
              }
              if (raw.documentation) {
                const docText =
                  typeof raw.documentation === "string" ? raw.documentation : raw.documentation.value || "";
                ci.documentation = new vscode.MarkdownString(docText);
              }
              if (raw.filterText) {
                ci.filterText = raw.filterText;
              }
              if (raw.sortText) {
                ci.sortText = raw.sortText;
              }
              if (raw.textEdit && raw.textEdit.range) {
                ci.range = lspRangeToVsRange(raw.textEdit.range);
                ci.insertText = raw.textEdit.newText;
              } else if (raw.insertText) {
                ci.insertText = raw.insertText;
              }
              return ci;
            });
            return new vscode.CompletionList(items, false);
          } catch (_) {
            return null;
          }
        },
      },
      ...TRIGGER_CHARS
    )
  );

  // Go to Definition provider
  context.subscriptions.push(
    vscode.languages.registerDefinitionProvider(selector, {
      async provideDefinition(document, position) {
        if (!lspClient || !lspClient.proc) {
          return null;
        }
        try {
          if (lspClient.readyPromise) {
            await lspClient.readyPromise;
          }
          const res = await lspClient.sendRequest("textDocument/definition", {
            textDocument: { uri: document.uri.toString() },
            position: { line: position.line, character: position.character },
          });
          if (!res) {
            return null;
          }
          const locs = Array.isArray(res) ? res : [res];
          return locs.map((loc) => new vscode.Location(vscode.Uri.parse(loc.uri), lspRangeToVsRange(loc.range)));
        } catch (_) {
          return null;
        }
      },
    })
  );

  // Document Symbol (Outline) provider
  context.subscriptions.push(
    vscode.languages.registerDocumentSymbolProvider(selector, {
      async provideDocumentSymbols(document) {
        if (!lspClient || !lspClient.proc) {
          return [];
        }
        try {
          if (lspClient.readyPromise) {
            await lspClient.readyPromise;
          }
          const res = await lspClient.sendRequest("textDocument/documentSymbol", {
            textDocument: { uri: document.uri.toString() },
          });
          if (!Array.isArray(res)) {
            return [];
          }
          return res.map(convertDocumentSymbol);
        } catch (_) {
          return [];
        }
      },
    })
  );

  // Commands: Run, Check, Build, REPL, Restart Server
  context.subscriptions.push(
    vscode.commands.registerCommand("stak.runFile", async () => {
      const filePath = await getActiveStakFile();
      if (!filePath) {
        return;
      }
      const conf = vscode.workspace.getConfiguration("stak");
      const args = ["run"];
      if (conf.get("noContracts", false)) {
        args.push("--no-contracts");
      }
      if (conf.get("debugPy", false)) {
        args.push("--debug-py");
      }
      args.push(filePath);
      const term = getOrCreateTerminal();
      term.show(true);
      term.sendText(formatShellCommand(args), true);
    }),

    vscode.commands.registerCommand("stak.checkFile", async () => {
      const filePath = await getActiveStakFile();
      if (!filePath) {
        return;
      }
      outputChannel.clear();
      const res = await runStakExec(["check", filePath], path.dirname(filePath));
      if (res.stdout) {
        outputChannel.append(res.stdout);
      }
      if (res.stderr) {
        outputChannel.append(res.stderr);
      }
      if (res.exitCode === 0) {
        vscode.window.showInformationMessage(`Stak check passed: ${path.basename(filePath)}`);
      } else {
        outputChannel.show(true);
        vscode.window.showErrorMessage(`Stak check failed for ${path.basename(filePath)}. See 'Stak' output.`);
      }
    }),

    vscode.commands.registerCommand("stak.buildFile", async () => {
      const filePath = await getActiveStakFile();
      if (!filePath) {
        return;
      }
      const conf = vscode.workspace.getConfiguration("stak");
      const args = ["build"];
      if (conf.get("noContracts", false)) {
        args.push("--no-contracts");
      }
      args.push(filePath);

      outputChannel.clear();
      const res = await runStakExec(args, path.dirname(filePath));
      if (res.stdout) {
        outputChannel.append(res.stdout);
      }
      if (res.stderr) {
        outputChannel.append(res.stderr);
      }
      if (res.exitCode === 0) {
        const parsed = path.parse(filePath);
        const outPy = parsed.ext === ".py" ? filePath + ".py" : path.join(parsed.dir, parsed.name + ".py");
        const choice = await vscode.window.showInformationMessage(
          `Built ${path.basename(outPy)}`,
          "Open Generated .py"
        );
        if (choice === "Open Generated .py" && fs.existsSync(outPy)) {
          const doc = await vscode.workspace.openTextDocument(outPy);
          await vscode.window.showTextDocument(doc, { preview: false });
        }
      } else {
        outputChannel.show(true);
        vscode.window.showErrorMessage(`Stak build failed for ${path.basename(filePath)}. See 'Stak' output.`);
      }
    }),

    vscode.commands.registerCommand("stak.openRepl", () => {
      const conf = vscode.workspace.getConfiguration("stak");
      const args = ["repl"];
      if (conf.get("noContracts", false)) {
        args.push("--no-contracts");
      }
      if (conf.get("debugPy", false)) {
        args.push("--debug-py");
      }
      const term = vscode.window.createTerminal("Stak REPL");
      term.show(true);
      term.sendText(formatShellCommand(args), true);
    }),

    vscode.commands.registerCommand("stak.restartServer", async () => {
      if (!lspClient) {
        lspClient = new StakLspClient(lspOutputChannel, diagnostics);
        await lspClient.start();
        lspClient.syncOpenDocuments();
      } else {
        await lspClient.restart();
      }
      vscode.window.showInformationMessage("Stak Language Server restarted.");
    })
  );
}

async function deactivate() {
  if (lspClient) {
    await lspClient.stop();
    lspClient = null;
  }
}

module.exports = {
  activate,
  deactivate,
  StakLspClient,
  resolveStakCommand,
};
