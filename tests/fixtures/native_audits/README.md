Synthetic sample exports for tests/test_native_audit.py (TH-002). Every id, object, problem and solution text is made up.
Columns follow the shape of Workday's delivered exception audits (object, classification, severity, problem, solution).
Planted cases: Security has 1 Critical, 6 Warning, 3 Information (red); Business Process has 2 Warning (green);
Integration is in the run_report JSON shape with 6 Warning (amber); Journal Entry and Payroll carry planted name,
bank number and amount columns that must never reach stored evidence; Security Health Checkup has one met
recommendation that is skipped. The other audits of the pack have no file here, so their checks end as error.
