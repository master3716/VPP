// Starts the V++ language server and adds the commands.
const vscode = require("vscode");
const { LanguageClient } = require("vscode-languageclient/node");

let client;

const command = () => vscode.workspace.getConfiguration("vpp").get("command");

async function start() {
  const [exe, ...args] = command();
  client = new LanguageClient(
    "vpp",
    "V++",
    { command: exe, args: [...args, "lsp"], options: { shell: process.platform === "win32" && !/\.exe$/i.test(exe) } },
    { documentSelector: [{ scheme: "file", language: "vpp" }] },
  );
  try {
    await client.start();
  } catch {
    client = undefined;
    const pick = await vscode.window.showErrorMessage(
      `V++ could not start "${command().join(" ")} lsp". Is V++ installed?`, "How to install", "Settings");
    if (pick === "How to install") vscode.env.openExternal(vscode.Uri.parse("https://github.com/master3716/VPP#quick-start"));
    if (pick === "Settings") vscode.commands.executeCommand("workbench.action.openSettings", "vpp.command");
  }
}

async function stop() {
  const old = client;
  client = undefined;
  await old?.stop();
}

// A task gets its arguments as a list, so file names with spaces or quotes are safe.
function inTerminal(...args) {
  const [exe, ...first] = command();
  const task = new vscode.Task({ type: "vpp", args }, vscode.TaskScope.Workspace, args[0], "V++",
    new vscode.ProcessExecution(exe, [...first, ...args]));
  task.presentationOptions = { focus: true, panel: vscode.TaskPanelKind.Dedicated };
  return vscode.tasks.executeTask(task);
}

async function onScript(what) {
  const doc = vscode.window.activeTextEditor?.document;
  if (doc?.languageId !== "vpp") return;
  if (doc.isUntitled || (doc.isDirty && !(await doc.save()))) {
    vscode.window.showWarningMessage("Save the script first.");
    return;
  }
  await inTerminal(what, doc.uri.fsPath);
}

exports.activate = async (context) => {
  const add = (name, run) => context.subscriptions.push(vscode.commands.registerCommand(name, run));
  for (const what of ["run", "build", "explain", "review"]) add(`vpp.${what}`, () => onScript(what));
  add("vpp.agent", () => inTerminal("compiler", "agent"));
  add("vpp.restart", async () => { await stop(); await start(); });
  context.subscriptions.push(
    vscode.workspace.onDidChangeConfiguration(async (e) => { if (e.affectsConfiguration("vpp.command")) { await stop(); await start(); } }),
    vscode.workspace.onDidGrantWorkspaceTrust(() => start()),
  );
  if (vscode.workspace.isTrusted) await start();
};

exports.deactivate = stop;
