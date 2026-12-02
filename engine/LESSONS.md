
## INT-027 number rounding, second pass
- Double-based rounding (`floor(x*10^d+0.5)`) is not portable: libxml2 and Python parse the same decimal text into
  different doubles (1.235, 1.1725), so the two targets disagreed on half-way values. Round on the decimal text and
  only convert an integer of at most 15 digits to a number, which every processor holds exactly.

## INT-018 blueprint as a second source
- Bind concepts, not columns: the mapping already names a concept per field, so a second source is one more binding
  file plus a SQL generator. The Workday report alias becomes the JSON key, so the runtime needs no change.
- Record gaps with reasons instead of near-misses. The blueprint's single `preferred_name` cannot honestly fill SCIM's
  givenName/familyName, so they stay blank and the test proves only those two differ.
- The blueprint's worker_current view (migration 0006) is the right spine; joining assignment directly needs the
  bitemporal filters repeated everywhere.

## INT-006 value maps
- Workday's delivered Genders and Frequencies reports (search the name) list reference values without any API
  access, so a value check needs only a signed-in browser.
- A customer's own configuration is tenant data even when it holds no people (Security, SEC-003/SEC-022): the
  repo lists only delivered defaults; values read from a tenant go to the private capture folder, and customer
  differences go in that integration's decisions.yaml.
