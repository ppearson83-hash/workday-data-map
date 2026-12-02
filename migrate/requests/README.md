# Run requests

Each JSON file here asks the `migrate` workflow to run one pipeline command, for example
`{"command": "history", "args": {"from": "2020-01", "to": "2020-01", "apply": true}}`.
Pushing a new file runs it once. Files are never edited or reused; add the next number.
