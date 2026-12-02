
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

## INT-002 ingest adapters
- A field list or schema should hold no people, so the gate runs in strict mode there: anything found means the
  wrong file was sent, and scrubbing it would hide that.
- Make guesses visible and blocking: adapters mark `unsure`, and the build refuses until a person clears them.
  A silent best guess in a spec turns into a wrong file at the supplier.
- Code lists in field tables use ';' both between codes and inside meanings; split on ';' only when a `code=`
  follows.
- The runtime writes XML elements only, so XSD attributes are reported in source_notes rather than emitted as
  fields the build would fail on.

## INT-007 engine tools
- Take the caller from the transport, never from tool arguments, and refuse unknown arguments, or a caller can
  name someone else in the audit log.
- Make the tool and the build share one function for each stage (build.resolved_mapping) and test the tool against
  the committed CLI output byte for byte; two copies of a stage drift.
- Log a hash of the spec, not the spec: the audit log should prove what ran without becoming a second copy of a
  customer's layout.

## INT-009 inbound loads
- Check the supplier's own count and control total before anything else, and make the totals add up three ways
  (file = loaded + rejected, loaded = requests). A load that only checks itself can't catch a truncated file.
- Reference IDs (Time Off Types and the like) are tenant configuration: map supplier codes explicitly and reject
  unmapped codes. A default type would put a sick day on the holiday balance.
- Keep a subset of the published schema next to the operation and say it is a subset: a request that passes it
  passes the full schema, and the file stays small enough to read.
- The community schema host is blocked from the cloud sandbox. Read it in a signed-in browser and compare
  element names, order, types and ID enumerations.

## SEC-023 security design
- A column is often secured by many domains, including set-up and functional ones (a payroll system or time-off
  calculation domain). A plain set cover picks those because they cover more fields. Limit the choice to data
  domains, and break ties on class before exposure.
- Public Reporting Items exposes about 14,000 columns. Names sit there, so most people integrations carry one
  exposure warning that nobody can remove. Read the warning as "check", not "fail".
- Let a decision raise a class but never lower it. Otherwise one line in decisions.yaml can turn a date of birth
  into public.
