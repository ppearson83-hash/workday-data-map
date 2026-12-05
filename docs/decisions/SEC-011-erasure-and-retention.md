# SEC-011: erasure on an append-only, hash-chained log, and a retention schedule

Status: decided, 5 December 2026, under the owner's standing approval of recommended options. Owner: Security.
Schedule: `security/privacy/retention.csv`, checked by `security/tests/test_retention.py`. This record is the
first, research-only slice of SEC-011. It changes no schema. The build slices are listed at the end.

## The problem

- `event_log` and `sod_audit` refuse UPDATE, DELETE and TRUNCATE from everyone, the owner included (0005, 0021).
- SEC-007 (0046) hash-chains every row. Each link stores
  `row_hash = sha256(prev_hash || row text)`.
  - For `event_log`, the row text covers `payload`, `previous` and `rationale`.
  - For `sod_audit`, it covers `old_row` and `new_row`.
- Those columns hold personal values:
  - names on a hire;
  - pay amounts on a pay change;
  - phone numbers on a contact change.

  The sensitivity register classes `event_log.payload` and `previous` as `bank`, the highest class they can carry.
- UK GDPR still requires two things:
  - a leaver's and a rejected candidate's data must go on a schedule (Article 5(1)(e));
  - a person can ask for erasure (Article 17), and for a copy of everything about them within one month
    (Article 15).
- Today the only erasure path is `core_bank_erase` (0043). It nulls bank numbers in history tables, which are not
  hashed, so it never had to touch the chain.

## Options

| | A. Crypto-shredding | B. Salted commitment and tombstone (chosen) | C. Tombstone, skip the hash |
|---|---|---|---|
| How | Personal payload fields are encrypted with a per-person key. Erasure destroys the key and writes a tombstone event. | The chain hashes a salted digest of the personal columns instead of their values. Each row has a 32-byte random salt in an erasable side table. Erasure nulls the values, destroys the salt and writes a tombstone event. | Erasure nulls the values. The verifier skips the row-text check for rows that a later erasure event names. |
| Chain after erasure | Verifies. It hashed the ciphertext. | Verifies in full. The stored digest still matches the link, and who, what type, which subject and when are all still proven. | Links still join up, but nothing about the erased row is proven any more, not even its metadata. |
| Every reader of payload | Must decrypt: replay, projections, the as-known timeline, `v_event_audit`, the outbox, rpt views, the verifier. Row security (AI-045) gains a per-row key lookup. | Unchanged. The values stay in plain columns until they are erased. | Unchanged. |
| Backups | Erased only if the keys live outside the database's backups. That needs a key service (a KMS), which is not free, or a second database with its own short backup cycle. If the keys sit in Postgres, they are restored with the data. | Restored backups hold the values until they age out. The erasure register (ids only) is re-applied before a restored database opens (below). | Same as B. |
| Brute force on what remains | None, if the cipher is sound. | None. The salt is 32 random bytes, and it is destroyed with the values. | None. Nothing remains. |
| Cost to build | Large: every writer and reader changes, plus key management. | Medium: one migration (chain text version 2, salt table, erasure function), the verifier and the export. | Small, but it weakens SEC-007. |

## Decision

**Option B, a salted commitment with a tombstone.**

1. **Chain text version 2.** For new rows, the row text replaces `payload`, `previous` and `rationale` (and in
   `sod_audit`, `old_row` and `new_row`) with
   `personal_digest = sha256(salt || canonical text of those columns)`.
   - The digest is stored on the link (`audit_chain.personal_digest`).
   - The salt (32 random bytes from `gen_random_bytes`) goes in `audit_salt (log, row_id, salt)`. Only the owner
     and the verifier's export read it.
   - Every other column is hashed as it is today.
   - Version 1 rows stay version 1. Before production they are demo and test rows only, and SEC-014's gate
     already starts a production database empty.
2. **The verifier** (`security/audit/verify_chain.py`):
   - while the salt and values are present, recomputes the digest from them;
   - once both are gone and a tombstone names the row, takes the stored digest as it is;
   - fails if a row has lost its values without a tombstone naming it.
3. **Erasure** (`core_person_erase(person, reason)`, a later slice) follows the shape of `core_bank_erase`:
   - a privacy_officer, as a person, never an agent, never on their own record, with a reason;
   - nulls the personal columns of every event and audit row whose subject is the person, or whose payload names
     them;
   - deletes their salts;
   - deletes or nulls their rows in projections and history tables;
   - writes one `person.erased` event with counts only.
   - A narrow owner-only guard, like 0043's bank guard, lets only that transaction touch those columns.
4. **The erasure register.**
   - `erasure_register` holds person ids and dates only, never a name.
   - It is copied to the export store that the audit anchor already writes outside the database.
   - The restore runbook and SEC-014's restore drill re-apply it after any restore, before the database takes
     traffic.
   - This is how "a backup restore test returns no personal data" holds: backups age out on their own schedule,
     and a restore is never opened with the data still in it.
5. **Retention runs as a service account** (SEC-029): `privacy-retention`, with one owner, a ceiling per run and a
   kill switch.
   - It never decides alone. Each run proposes the people past their period, one inbox task per batch.
   - A privacy officer approves the batch, and the same erasure function then runs.
   - Deleting by rule without a person is out until the schedule's legal bases are confirmed.

Crypto-shredding was rejected for three reasons:

- On a free stack its main advantage, reaching backups, only holds with a key store outside the database.
- It would rewrite every reader of the event log.
- B keeps the SEC-007 proof of who did what intact after erasure.

C was rejected because it gives up that proof.

## Retention schedule

`security/privacy/retention.csv` has:

- one row per sensitivity class (from `security/sensitivity/register.csv`);
- rows for candidates and leavers;
- rows for the logs that are not personal values: the read log, agent runs and event metadata.

Each row gives the period, the date it starts from, what happens, a legal basis, and `basis_status`. Every basis is
still `placeholder`: the periods are UK defaults with their reasoning given, and counsel confirms them before go-live.
The test fails if:

- a class in the register has no row;
- a candidate or leaver row is missing;
- a basis is empty.

## What the subject access export must cover

There is no vector store in the core today: `pgvector` appears only in the PSA blueprint's reference schema. The
export and erasure stores, and their discovery rule, are listed below.

- **Projections and history:** every core table with a column that references `person` or `employment`, found
  from the schema, not from a hand-kept list, so a new table is covered or the test fails.
- **Events:**
  - `event_log` where the person is the subject or the actor, or their id appears in the payload;
  - `sod_audit` rows on their records.
- **Read and access logs:** `read_log` where the person is the subject (and, as the reader, their own reads).
- **Embeddings:** any future table with a `vector` column must carry a `subject_person_id`. The discovery test
  refuses a vector column without one.

## Build slices (after this record)

1. **Erasure.** Core migration (number from Platform's register):
   - chain text version 2, `audit_salt`, `personal_digest`;
   - `erasure_register`, `core_person_erase` and the guard;
   - the verifier change;
   - a seeded rejected candidate is erased, and the chain still verifies.
2. **Subject access export and "My data".**
   - `core_subject_export(person)`, with discovery from the schema, a planted-row test for every store, and a
     `my_data` read for the signed-in person;
   - then the page.
3. **Retention job.** The `privacy-retention` service account proposes batches to a privacy officer's inbox, every
   run is logged, and a seeded record past its period is shredded after approval.
4. **Restore re-applies the register.** SEC-014's restore drill gains one step and one check.
