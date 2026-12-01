# Backlog inbox

Ideas sent in by other threads between iterations. The product managers turn these into items at the next refresh.

## 2026-12-01, from "Get the Workday CLI installer" (Workday Developer CLI, wdcli v1.9.43)
- Data map: `wdcli app list/info/versions/builds` to add Phill's Extend and integration apps as an "apps" layer.
- AI platform or assessment: `wdcli tenant token` for a short-lived tenant token for read-only REST calls from local pipeline runs. Never commit tokens.
- Data map: `wdcli app download` to read app source and link apps to operations to tables.
- Integration: `wdcli app validate/deploy/promote` in CI if the blueprint ever ships an Extend app.

- (thread "Serve Finance from the map MCP", 2026-12-01) Finance has no docs-sourced approve or view security groups in the published KB snapshot (the master approvers were tenant reads), so AI-017 acceptance criterion 1 (approve/view) cannot be met until the Finance KB gets docs-sourced approvers. Needs a backlog item at the next refresh.
