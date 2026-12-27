// The drive your songs are on, when it isn't connected: TunesBack still has your plays then, but
// covers are in the song files. The steps to connect it are the same everywhere; set-up shows them
// as its last step, and the reminder above the pages in a dialog.

import { call, forgetMissingArtwork } from "../api.js";
import { h, icon, toast } from "../util.js";

export const driveName = (drive) => drive.host || drive.name;

export async function missingDrives() {
  return (await call("missing_drives")).drives || [];
}

/**
 * Get a drive connected, step by step. `draw({title, body, action, busy, run})` shows where it's
 * at: the main button says `action` and calls `run`. `done` is called once it's connected.
 */
export function connectDrive(drive, draw, done) {
  const name = driveName(drive);
  let step = drive.host ? "connect" : "plug_in";
  let user = "";
  let error = null;

  const why = "TunesBack has your play history, but album covers come from the song files, and that drive isn't connected.";
  const steps = {
    connect: () => ({ action: "Connect", body: [h("p", why)] }),
    plug_in: () => ({ action: "Check again", body: [h("p", why), h("p", "Plug it in, then check again.")] }),
    user: () => ({
      action: "Sign in",
      body: [
        h("p", `Which user name do you have on ${name}? Your system asks for the password next. TunesBack never sees it.`),
        h("input.input.drive-user", {
          "data-autofocus": true, type: "text", value: user, "aria-label": `User name on ${name}`, spellcheck: "false", autocomplete: "off",
          oninput: (e) => { user = e.target.value; },
          onkeydown: (e) => { if (e.key === "Enter") run(); },
        }),
      ],
    }),
    sign_in: () => ({
      action: "I've signed in",
      body: [h("p", `${name} just opened in your file manager. Sign in there if it asks, then come back here.`)],
    }),
  };

  function show(busy = false) {
    const view = steps[step]();
    if (error) view.body.push(h("p.oobe-result.error", { role: "alert" }, error));
    draw({ title: `Your songs are on ${name}`, busy, run, ...view });
  }

  async function run() {
    const before = step;
    error = null;
    show(true);
    const result = await call("connect_drive", { drive, user, sign_in: step !== "sign_in" });
    if (result.connected) {
      forgetMissingArtwork();
      return done();
    }
    if (result.error) {
      error = result.error;
    } else {
      step = result.step;
      user = result.user || user;
      if (before === "sign_in" || before === "plug_in") error = `${name} still isn't connected.`;
    }
    show();
  }

  show();
}

/** One line above the pages while a drive is missing, until it's connected or you close it. */
export async function remindAboutDrives(onConnected) {
  const [drive] = await missingDrives();
  if (drive) remind(drive, onConnected);
}

function remind(drive, onConnected) {
  const notice = document.getElementById("notice");
  const dialog = document.getElementById("message-dialog");
  const name = driveName(drive);
  let asked = false; // the dialog only opens once there's something for you to do
  let dismissed = false;

  const button = (label, { busy, run }) =>
    h("button.btn.btn-primary", { type: "button", disabled: busy, onclick: () => { asked = true; run(); } }, label);

  const openDialog = () => {
    dialog.showModal();
    dialog.addEventListener("close", () => {
      if (dismissed) return;
      dismissed = true;
      if (!notice.hidden) remind(drive, onConnected); // "Not now": Connect starts over
    }, { once: true });
  };

  connectDrive(drive, (view) => {
    if (dismissed) return;
    notice.hidden = false;
    notice.replaceChildren(
      icon("server"),
      h("span", `Your songs are on ${name}, which isn't connected, so their album covers are missing.`),
      button(view.busy ? "Connecting…" : drive.host ? "Connect" : "Check again", view),
      h("button.btn.btn-ghost.notice-close", { type: "button", "aria-label": "Close until TunesBack starts again", onclick: () => { notice.hidden = true; } }, icon("close")));
    if (!asked || (view.busy && !dialog.open)) return;
    dialog.replaceChildren(
      h("div.dialog-head", h("h2", { id: "message-title", tabindex: "-1" }, view.title)),
      h("div.dialog-body", view.body),
      h("div.dialog-foot",
        h("button.btn", { type: "button", onclick: () => dialog.close() }, "Not now"),
        button(view.busy ? "One moment…" : view.action, view)));
    if (!dialog.open) openDialog();
    dialog.querySelector("[data-autofocus]")?.focus();
  }, () => {
    notice.hidden = true;
    if (!dismissed && dialog.open) dialog.close();
    dismissed = true;
    toast(`${name} is connected`);
    onConnected();
    remindAboutDrives(onConnected); // the next one, if there is one
  });
}
