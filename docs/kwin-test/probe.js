(function () {
    var plasma6 = typeof workspace.windowList === "function";
    var l = plasma6 ? workspace.windowList() : workspace.clientList();
    var out = [];
    for (var i = 0; i < l.length; i++) {
        var w = l[i];
        try {
            var g = w.frameGeometry;
            out.push([w.caption, w.resourceClass, w.pid, "below=" + w.keepBelow, "noborder=" + w.noBorder, "skiptb=" + w.skipTaskbar,
                  "desk=" + (plasma6 ? w.desktops.length : w.onAllDesktops), "geo=" + g.x + "," + g.y + "," + g.width + "x" + g.height,
                  "normal=" + w.normalWindow, "min=" + w.minimized].join("|"));
        } catch (e) { out.push("ERR " + e); }
    }
    callDBus("probe.Test", "/", "probe.If", "Dump", out.join("\n") || "(vacio)");
})();
