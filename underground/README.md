# The map's underground

On the street plan, tables are buildings. Under the street sit the ways data gets in and out of them, in levels by
how open the access is. Level 1, just below the street, is the most open; level 5, at the bottom, only Workday's own
implementation tooling can use.

| Level | What | Who can use it |
|---|---|---|
| 1 | Public REST APIs | Anyone with an API client and an OAuth scope |
| 2 | Public SOAP web services | An integration system user with Get or Put access to the operation's domains |
| 3 | Reports and delivered connectors (RaaS, EIB, Core Connectors, PECI, PICOF, Cloud Connect, Document Transformation) | Someone who builds a report or integration system in the tenant |
| 4 | Custom builds (Studio, Orchestrate, Extend) | A developer with the extra tooling or licence |
| 5 | Implementer-only services ("Versioned But Not Public") | Only implementation suites and tenant-to-tenant loads |

Each station is a web service, an integration type or an implementation service. Click one on the map to light up
the buildings it reaches; zoom in to see its operations as platforms. A selected building lists the routes under it.

## Files

| File | Public | What |
|---|---|---|
| `levels.json` | yes | The levels and the integration types, in our own words. Each type names its pattern in `engine/knowledge/patterns.yaml` and what it reaches |
| `implementer_summary.json` | in the repo, not served | Catalogue-level counts from the implementation components catalogue: per implementation service, how many components and which map tables. No component names, ids, dates or suite names |
| `routes.json` | yes, served | Built by `build.py`; what the map draws |
| `build.py` | | `python3 underground/build.py` rebuilds `routes.json`; `--check` fails on drift (tests/test_underground.py) |
| `implementer.py` | | Rebuilds `implementer_summary.json` from the private catalogue, and writes the private component list next to it |

REST or SOAP comes from the knowledge base snapshots; operations they do not list are SOAP when their name starts
with their service, REST otherwise. Tables per operation come from `data/apis.parquet` and `data/op_table_map.parquet`.
Implementation components are matched to tables by exact name (component or its load or export object), so only
about one in seven implementer-only components has a table link today.

## Private detail, local only

The implementer-only component names are Workday-derived and stay private. To see them on the map, run the local
viewer with the catalogue folder:

```
python3 underground/implementer.py --catalog /path/to/implementation-catalog/
IMPLEMENTATION_CATALOG_DIR=/path/to/implementation-catalog/ npm run local
```

Then open http://localhost:4000/#map/underground. The public site never requests or serves this file.

## Your tenant's integrations, local only

`integrations/build.py` writes a private `overlay.json` of the tenant's own integrations (type, operations, tables,
field count, last run). Point the local viewer at it and each station shows a blue badge with how many of the
tenant's integrations use it, the operations they call are outlined, and a station's panel lists them:

```
INTEGRATION_INVENTORY=/path/to/store/integrations/overlay.json npm run local
```
