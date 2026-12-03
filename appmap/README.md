# Apps layer (MAP-025)

What has been built on Workday (Extend and integration apps), linked to the operations each app calls and the
tables those operations read or write, so you can see which apps to retest when a table or operation changes.

A customer's apps are its own configuration, so the real list never enters this repository or the public site
(SEC-003). `appmap/apps.py` refuses to write inside the repository.

| Step | Command | Writes (private) |
|---|---|---|
| List the apps | `python3 appmap/apps.py capture --out <private folder>` (needs a signed-in `wdcli`) | `apps.json`: app id, name, kind, version, build date, capture date, source `wdcli` |
| Download the source | `wdcli app download <id>` into `<private folder>/source/<id>/` | the app source |
| Link to the map | `python3 appmap/apps.py scan --out <private folder>` | `apps_links.json`: links (app, call, operation, tables, file, line, source, confidence) and the unresolved calls |
| Look at them | `APPS_LINKS=<private folder>/apps_links.json npm run local` | the Apps tab on each table, and `#integrations/apps` |

The public page `#integrations/apps` shows invented sample apps from `appmap/sample/`
(`python3 appmap/apps.py sample` rebuilds `appmap/sample_apps.json`).

How calls are found: a SOAP call written `Service.Operation` or `Service/Operation` (confidence medium when it
names a catalogue operation exactly), and a REST path `/<service>/v<n>/<resource>` with the HTTP method on the
same or the previous line (confidence low, matched by name). Every other reference is listed as unresolved with
its file and line. The `wdcli` output is read as JSON, or as a plain table with a header row.
