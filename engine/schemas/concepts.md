# Concept library (knowledge/concepts.yaml)

A concept is a business meaning that integration specs ask for again and again (legal first name,
national insurance number, date of hire, pensionable pay...). The resolver maps each spec field to a concept
(by hint, name, synonyms or description), then the concept to Workday sources from the data map.
Concepts are the reusable part: once "national id (UK NINO)" is mapped, every future supplier spec that asks for it
resolves for free.

```yaml
person.legal_first_name:
  label: "Legal first name"
  group: person | worker | pension | job | org | address | contact | compensation | payroll | benefits | time | bank | identity | other
  type: string
  synonyms: [forename, forename1, first name, given name, givenname, firstname]   # lower-case, matched against field name and description
  workday:
    # best source first. table/column must exist in data/columns.parquet (workday_core catalog)
    - table: worker
      column: legal_name_first_name
      raas_field: "Legal Name - First Name"     # field name as a report writer sees it (usually == catalog 'field')
      ws_path: "Get_Workers/Response_Data/Worker/Worker_Data/Personal_Data/Name_Data/Legal_Name_Data/Name_Detail_Data/First_Name"
      confidence: high | medium | low
  transform: [{op: remove_chars, chars: " "}]   # optional machine ops (see ie/transforms.py), applied before spec-derived ops
  transform_hint: "trim; uppercase if supplier needs it"
  notes: "edge cases: multiple nationalities, preferred vs legal..."
```
