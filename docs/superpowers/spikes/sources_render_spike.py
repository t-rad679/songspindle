"""The Sources dashboard spike (design 2026-10-20, §9).

Builds a throwaway subtree DIRECTLY UNDER `root` over raw ETAPI — a dashboard book note
holding a `render` note whose HTML child embeds a JSON data block and whose frontend
script child answers the spike's questions on screen — then, with `--teardown`, deletes
it and sweeps for residue. Never touches the SongSpindle library note; the discipline is
docs/TRILIUM.md's "live checklist".

    .venv/bin/python docs/superpowers/spikes/sources_render_spike.py build
    .venv/bin/python docs/superpowers/spikes/sources_render_spike.py teardown
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from songspindle.backends.trilium.etapi import EtapiClient, read_token

MARK = "songspindleSpike"                        # every note the spike creates carries this label
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "songspindle" / "etapi-token"
DEFAULT_SCRIPT_MIME = "application/javascript;env=frontend"

HTML = (
    '<p id="tt-boot">Q2 NO: the frontend script has not run (this line should have been replaced).</p>'
    '<div id="tt-root"></div>'
    '<script type="application/json" id="songspindle-data">{"q6": "the data block survived", "n": 3}</script>'
)

JS = r"""(function () {
  var $root = api.$container;
  var jq = (typeof jQuery !== "undefined") ? jQuery : $root.constructor;
  var $boot = $root.find("#tt-boot");
  var $out = $root.find("#tt-root");
  var dataMsg;
  try { var d = JSON.parse($root.find("#songspindle-data").text()); dataMsg = "Q6 yes: " + d.q6 + " (n=" + d.n + ")"; }
  catch (e) { dataMsg = "Q6 NO: data block missing or unparseable: " + e; }
  $boot.text("Q2 yes: api.$container + jQuery work (" + (typeof jQuery !== "undefined" ? "global jQuery" : "constructor fallback") + ")");
  jq("<p>").text(dataMsg).appendTo($out);
  jq("<p>").append(jq("<a>").attr({href: "https://example.com/", target: "_blank", rel: "noopener"})
    .text("Q5: click me - does a new tab open, the system browser, or nothing?")).appendTo($out);
  var $btn = jq('<button type="button">').text("Q4: copy 'songspindle spike' to the clipboard").appendTo($out);
  var $res = jq("<span>").text(" (not tried yet)").appendTo($out);
  function fallback(text) {
    var ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    var ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta); return ok;
  }
  $btn.on("click", function () {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText("songspindle spike").then(
        function () { $res.text(" navigator.clipboard OK - paste somewhere to confirm"); },
        function (e) { $res.text(" navigator.clipboard FAILED (" + e + "); execCommand fallback: " + (fallback("songspindle spike") ? "OK" : "failed")); });
    } else {
      $res.text(" no navigator.clipboard here; execCommand fallback: " + (fallback("songspindle spike") ? "OK" : "failed"));
    }
  });
  jq("<p>").append(jq('<input type="search" placeholder="Q2b: an input element survived">')).appendTo($out);
})();"""


def _client(args: argparse.Namespace) -> EtapiClient:
    return EtapiClient(args.etapi_url, read_token(str(args.token_file)))


def build(args: argparse.Namespace) -> int:
    c = _client(args)
    dash, _ = c.create_note("root", "SongSpindle sources spike (throwaway)", "book", "")
    did = dash["noteId"]
    c.create_attribute(did, "label", MARK, "")
    c.create_attribute(did, "label", "viewType", "dashboard")
    card, _ = c.create_note(did, "A plain text card (throwaway)", "text", "<p>Q1: if the render card below shows beside this one, the answer is yes.</p>")
    c.create_attribute(card["noteId"], "label", MARK, "")
    render, _ = c.create_note(did, "Sources (spike)", "render", "")
    rid = render["noteId"]
    c.create_attribute(rid, "label", MARK, "")
    html, _ = c.create_note(rid, "Sources view (spike)", "code", HTML, mime="text/html")
    hid = html["noteId"]
    c.create_attribute(hid, "label", MARK, "")
    script, _ = c.create_note(hid, "Sources script (spike)", "code", JS, mime=args.script_mime)
    c.create_attribute(script["noteId"], "label", MARK, "")
    c.create_attribute(rid, "relation", "renderNote", hid)
    print(f"built: dashboard {did}, render note {rid}, html {hid}, script {script['noteId']} (mime {args.script_mime})")
    print("Open the dashboard note in the Trilium app (#root/" + did + ") and answer:")
    print("  Q1  does the render note show as a card on the dashboard beside the text card?")
    print("  Q2  does the render note's boot line read 'Q2 yes: api.$container + jQuery work'?")
    print("  Q3  (implied by Q2) did the script load with mime " + args.script_mime + "? if not, rebuild with --script-mime <other>")
    print("  Q4  press the copy button, paste somewhere: did navigator.clipboard work, or only the execCommand fallback?")
    print("  Q5  click the link: new tab, system browser, or nothing?")
    print("  Q6  does the 'Q6 yes: the data block survived (n=3)' line show? does the <input> show?")
    print("Then: .venv/bin/python docs/superpowers/spikes/sources_render_spike.py teardown")
    return 0


def teardown(args: argparse.Namespace) -> int:
    c = _client(args)
    hits = c.search(f"#{MARK}", include_archived=True, fast=True)
    # Delete top-down: a dashboard's delete cascades to its single-parent subtree.
    tops = [n for n in hits if "root" in n.get("parentNoteIds", [])]
    for n in tops:
        c.delete_note(n["noteId"])
        print(f"deleted {n['noteId']} ({n['title']}) and its subtree")
    left = c.search(f"#{MARK}", include_archived=True, fast=True)
    if left:
        print("RESIDUE after teardown: " + ", ".join(f"{n['noteId']} ({n['title']})" for n in left), file=sys.stderr)
        return 1
    print("sweep clean: no note carries #" + MARK)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("build", "teardown"))
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--script-mime", default=DEFAULT_SCRIPT_MIME, help="retry spelling for Q3 if the default does not load")
    args = p.parse_args(argv)
    return build(args) if args.action == "build" else teardown(args)


if __name__ == "__main__":
    raise SystemExit(main())
