// The drive your songs are on, when it isn't connected: TunesBack still has your plays then, but
// covers are in the song files. The steps to connect it are the same everywhere; set-up shows them
// as its last step, and the reminder above the pages and a library's card in a dialog.

import { call, forgetMissingArtwork } from "../api.js";
import { h, icon, toast } from "../util.js";

export const driveName = (drive) => drive.host || drive.name;

export async function missingDrives() {
  return (await call("missing_drives")).drives || [];
}

const SONGS_ARE_THERE = "TunesBack has your play history, but album covers come from the song files, and that drive isn't connected.";

/**
 * Get a drive connected, step by step. `draw({title, body, action, busy, run})` shows where it's
 * at: the main button says `action` and calls `run`. `done` is called once it's connected, with
 * `remembered`: whether TunesBack could keep the password, if it needed one.
 */
export function connectDrive(drive, draw, done, { title = `Your songs are on ${driveName(drive)}`, why = SONGS_ARE_THERE } = {}) {
  const name = driveName(drive);
  let step = drive.host ? "connect" : "plug_in";
  let user = "";
  let password = "";
  let error = null;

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
    // Only where TunesBack has to open the share itself: the Flatpak on KDE.
    password: () => ({
      action: "Sign in",
      body: [
        h("p", `Sign in with the user name and password you have on ${name}. TunesBack only reads from it, and keeps the password `
          + "encrypted on this computer."),
        h("input.input.drive-user", {
          "data-autofocus": !user, type: "text", value: user, placeholder: "User name", "aria-label": `User name on ${name}`,
          spellcheck: "false", autocomplete: "off", oninput: (e) => { user = e.target.value; },
          onkeydown: (e) => { if (e.key === "Enter") e.target.nextElementSibling.focus(); },
        }),
        h("input.input.drive-user", {
          "data-autofocus": !!user, type: "password", value: password, placeholder: "Password", "aria-label": `Password on ${name}`,
          autocomplete: "off", oninput: (e) => { password = e.target.value; },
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
    draw({ title, busy, run, ...view });
  }

  async function run() {
    const before = step;
    error = null;
    show(true);
    const signIn = step === "password" ? { password } : {};
    const result = await call("connect_drive", { drive, user, sign_in: step !== "sign_in", ...signIn });
    if (result.connected) {
      password = "";
      forgetMissingArtwork();
      return done(result);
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
  return run;
}

export function sayConnected(drive, { remembered }) {
  toast(`${driveName(drive)} is connected${remembered ? "" : ". Your password store isn't open, so TunesBack will ask again next time."}`);
}

function drawDialog(view, onClose) {
  const dialog = document.getElementById("message-dialog");
  dialog.replaceChildren(
    h("div.dialog-head", h("h2", { id: "message-title", tabindex: "-1" }, view.title)),
    h("div.dialog-body", view.body),
    h("div.dialog-foot",
      h("button.btn", { type: "button", onclick: () => dialog.close() }, "Not now"),
      h("button.btn.btn-primary", { type: "button", disabled: view.busy, onclick: view.run }, view.busy ? "One moment…" : view.action)));
  if (!dialog.open) {
    dialog.showModal();
    dialog.addEventListener("close", onClose, { once: true });
  }
  dialog.querySelector("[data-autofocus]")?.focus();
}

/** Connect the drive a library is on. The dialog only opens once there's something for you to do. */
export function connectLibraryDrive(drive, onConnected) {
  const dialog = document.getElementById("message-dialog");
  let started = false;
  let ended = false;
  const run = connectDrive(drive, (view) => {
    if (started && !ended && (dialog.open || !view.busy)) drawDialog(view, () => { ended = true; });
  }, (result) => {
    if (!ended && dialog.open) dialog.close();
    ended = true;
    sayConnected(drive, result);
    onConnected();
  }, { title: `Connect to ${driveName(drive)}`, why: "Your library is there." });
  started = true;
  run();
}

let closed = false; // the reminder, until TunesBack starts again

/** One line above the pages while a drive is missing, until it's connected or you close it. */
export async function remindAboutDrives(onConnected) {
  const [drive] = closed ? [] : await missingDrives();
  if (drive) remind(drive, onConnected);
  else document.getElementById("notice").hidden = true;
}

function remind(drive, onConnected) {
  const notice = document.getElementById("notice");
  const dialog = document.getElementById("message-dialog");
  const name = driveName(drive);
  let asked = false; // the dialog only opens once there's something for you to do
  let dismissed = false;

  connectDrive(drive, (view) => {
    if (dismissed) return;
    notice.hidden = false;
    notice.replaceChildren(
      icon("server"),
      h("span", `Your songs are on ${name}, which isn't connected, so their album covers are missing.`),
      h("button.btn.btn-primary", { type: "button", disabled: view.busy, onclick: () => { asked = true; view.run(); } },
        view.busy ? "Connecting…" : drive.host ? "Connect" : "Check again"),
      h("button.btn.btn-ghost.notice-close", { type: "button", "aria-label": "Close until TunesBack starts again", onclick: () => { closed = notice.hidden = true; } }, icon("close")));
    if (!asked || (view.busy && !dialog.open)) return;
    drawDialog(view, () => {
      if (dismissed) return;
      dismissed = true;
      if (!notice.hidden) remind(drive, onConnected); // "Not now": Connect starts over
    });
  }, (result) => {
    notice.hidden = true;
    if (!dismissed && dialog.open) dialog.close();
    dismissed = true;
    sayConnected(drive, result);
    onConnected();
  });
}
