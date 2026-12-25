"""Plain-text rendering for the terminal. HTML/CSV reports are a later phase."""


def format_preflight(report):
    L = []
    acct = report["account"]
    L.append("mqhealth preflight (tool %s)" % report["tool_version"])
    L.append("Account: %s (uid %s)  root=%s  member of '%s': %s" % (
        acct["user"], acct["uid"], acct["is_root"], acct["admin_group"], acct["in_admin_group"]))
    L.append("")
    L.append("Installations: %d" % len(report["installations"]))
    for i in report["installations"]:
        tools = ", ".join("%s=%s" % (t, "ok" if v["executable"] else ("NOT EXECUTABLE" if v["present"] else "missing"))
                          for t, v in i["tools"].items())
        L.append("  - %s  %s  version %s  [%s]" % (i["name"], i["path"], i["version"], tools))
    L.append("")
    L.append("Queue managers: %d (excluded by config: %d)" % (
        len(report["queue_managers"]), len(report["queue_managers_excluded"])))
    for q in report["queue_managers"]:
        sc, pr = q["state_check"], q["mqsc_probe"]
        L.append("  - %s  state=%s  [%s%s]  mqsc=%s" % (
            q["name"], sc["observed_state"], sc["status"],
            (", " + sc["reason"]) if sc["reason"] else "", pr["status"]))
        if sc["detail"]:
            L.append("      detail: %s" % sc["detail"])
        if pr.get("detail") and pr["status"] in ("failed", "unknown"):
            L.append("      mqsc: %s" % pr["detail"])
    L.append("")
    L.append("Checks:")
    for c in report["checks"]:
        extra = ""
        if c.get("mqsc_access"):
            extra = "  (MQSC access: %s)" % c["mqsc_access"]
        if c["note"]:
            extra += "  - " + c["note"]
        L.append("  %-20s %s%s" % (c["id"], c["status"], extra))
    if report["system_error_dirs"]:
        L.append("")
        L.append("System error directories:")
        for d in report["system_error_dirs"]:
            L.append("  %s  readable=%s" % (d["path"], d["readable"]))
    st = report.get("state")
    if st and st.get("configured"):
        L.append("")
        L.append("State directory: exists=%s ok=%s lock_available=%s" % (
            st.get("exists"), st.get("directory_ok"), st.get("lock_available")))
        for p in st.get("problems", []):
            L.append("  problem: %s" % p)
    if report["issues"]:
        L.append("")
        L.append("Issues:")
        for f in report["issues"]:
            L.append("  [%s%s] %s" % (f["status"], "/" + f["reason"] if f["reason"] else "", f["message"]))
    L.append("")
    L.append("Result: %s" % report["result"])
    return "\n".join(L)


def format_collect_summary(snapshot, path=None):
    L = []
    s = snapshot["summary"]
    L.append("mqhealth collect  run=%s  host=%s" % (snapshot["run"]["id"], snapshot["collector"]["host"]))
    L.append("Queue managers checked: %d   excluded: %d" % (
        s["queue_managers_checked"], s["queue_managers_excluded"]))
    L.append("Findings: " + "  ".join("%s=%d" % (k, v) for k, v in s["counts"].items() if v))
    for q in snapshot["queue_managers"]:
        for f in q["findings"]:
            L.append("  [%-8s] %s: %s" % (f["status"], q["name"], f["message"]))
    for f in snapshot["findings"]:
        L.append("  [%-8s] %s: %s" % (f["status"], f["object"], f["message"]))
    if path:
        L.append("Snapshot: %s" % path)
    return "\n".join(L)
