# Sealed customer inputs (TB-011)

A customer's data never sits in this public repository in plain text. It is sealed to the input key and only the
ciphertext is committed here, as `<name>.csv.cms`. A Tenant Build run opens it in memory with the `TB_INPUT_KEY`
secret and loads it through the same template, plan and apply path as the fictional demo files.

## Once: make the key (repository owner)

```
bash tenantbuild/inputs/new_key.sh     # needs openssl and a signed-in GitHub CLI
git add tenantbuild/inputs/recipient.pem
```

The script writes the public certificate `recipient.pem`, stores the private key as the `TB_INPUT_KEY` secret of the
main-only `tenant-write` environment, and deletes its own copy. This key pair is separate from the one that seals run
output (`timeline/recipient.pem`), so a run that can open inputs still cannot open earlier results.

## Each load

1. Keep the customer CSV outside the repository, or in `tenantbuild/local/` (git ignores it). Fill it from the
   template: `python3 -m tb.cli template <object>`, and check it: `python3 -m tb.cli check <object> <file.csv>`.
2. Seal it: `python3 -m tb.cli seal-input <file.csv> inputs/<name>.csv.cms` (from `tenantbuild/`). Pick a name
   that says nothing about the customer, such as `0012-workers.csv.cms`.
3. Merge the sealed file to main in its own pull request. A run with credentials reads main's files only (SEC-032).
4. Push a request that names it for the step, optionally in batches:
   `{"command": "plan", "tenant": "<fingerprint>", "package": "foundation", "steps": ["locations"],
   "data": {"locations": "inputs/0012-locations.csv.cms"}, "batch": {"size": 200, "number": 1}}`.
   The menu page (`python3 -m tb.cli menu <runs dir> <out.html>`) builds these requests.

The public log of a run on a sealed input says only how each step went, never a count or a value. The plan, the
requests and the results are in the sealed output, as for every run.

## What the size says

The plain text is padded with zero bytes to the next size band before it is encrypted (16 KiB, 64 KiB, 256 KiB,
1 MiB, 4 MiB, then multiples of 4 MiB), so the committed file's size hints at no row count (SEC-045).
