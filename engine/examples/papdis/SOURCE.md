# PAPDIS source

- **Standard:** Payroll and Pension Data Interface Standard (PAPDIS) **Version 1.1 FINAL**, Pensions BIB (BCS / IReeN / BASDA), dated 29 June 2015. `PAPDISVersion` value is `PAP11`. No later public version was found.
- **Primary URL (public copy hosted by pensionsync):** https://pensionsync.zendesk.com/hc/en-us/article_attachments/360020133078/PAPDIS_Version_1.1_FINAL__1_.pdf
- **Cross-checks (Smart Pension, PAPDIS 1.0 / PAP01, fields 1-43 only):**
  - https://cdn.prod.website-files.com/5de10f93d41c9b7a31b7c9ca/68ef7cf23eb15641eee895b1_7793378eaa1fa5d8325e080f6e1f243d_CSV%20Specification%20%E2%80%93%20PAPDIS%201.0%20%E2%80%93%20PAP01_Oct%202025.pdf
  - https://cdn.prod.website-files.com/5de10f93d41c9b7a31b7c9ca/60647ec21e276a048eda0d52_valid-papdis.csv (header row used to confirm exact column spellings)
  - https://smartpension.co.uk/support/en/articles/4598845-papdis-specifications-and-assessment-codes
- **Not reachable from this environment:** papdis.org, plsa.co.uk (the proxy refused them, and WebFetch could not read robots.txt).
- **Date read:** 2026-12-01. PDFs were read through a summarising fetch tool, not parsed locally, so check lengths and codes against the PDF before go-live.

## Fields to check

- Field status follows Appendix D for MessageFunctionCode 0. `AssessmentCode` is O in the standard but M at Smart Pension.
- `Postcode` is 10 characters in the standard and 12 at Smart Pension.
- `AEOptOutDate` is "C (28)" in Appendix D, but the notes say it is required on any opt-out.
- `TaxPeriod` for weekly-based periods is 01-56, never 55. Zero-padding is assumed.
- Smart Pension's sample CSV uses DD/MM/YYYY dates, but every spec says YYYY-MM-DD.
- Encoding, line endings and file naming are not specified by the standard. We assume utf-8, CRLF, and our own name pattern.
- The text says CSV files have "a title row" and "no header row and no trailer row". We read this as a column-name row only.
