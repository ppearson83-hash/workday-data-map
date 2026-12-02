
## INT-027 number rounding, second pass
- Double-based rounding (`floor(x*10^d+0.5)`) is not portable: libxml2 and Python parse the same decimal text into
  different doubles (1.235, 1.1725), so the two targets disagreed on half-way values. Round on the decimal text and
  only convert an integer of at most 15 digits to a number, which every processor holds exactly.
