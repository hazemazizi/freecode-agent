// FreeCode for VS Code (plan 09b): a sidebar chat backed by `freecode serve --stdio`.
import * as vscode from "vscode";
import { ChatViewProvider } from "./chatView";

export function activate(ctx: vscode.ExtensionContext): void {
  const log = vscode.window.createOutputChannel("FreeCode");
  const chat = ChatViewProvider.register(ctx, log);
  const reg = (id: string, fn: () => unknown) => ctx.subscriptions.push(vscode.commands.registerCommand(id, fn));
  reg("freecode.focus", () => vscode.commands.executeCommand(`${ChatViewProvider.viewId}.focus`));
  reg("freecode.restart", () => chat.restart());
  reg("freecode.stop", () => chat.stopTurn());
  reg("freecode.undo", () => chat.undo());
  reg("freecode.viewDiff", () => chat.viewTurnDiff());
  reg("freecode.newChat", () => chat.newChat());
  reg("freecode.showLog", () => log.show());
  ctx.subscriptions.push(log);
}

export function deactivate(): void {
  // the provider's disposable stops the server
}
