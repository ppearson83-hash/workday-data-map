# Broken fixture KB

Test fixture for kb/validate.py. `data_model/tables.csv` has one deliberately
broken join key: the table_id `workerr` (typo for `worker`), which is in
canonical format but does not resolve to data/tables.parquet.
