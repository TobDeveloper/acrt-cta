corporate_actions.csv - splits the automatic check can't see, applied in step 04.

One row per split:
  instrument  name as in universe.csv, e.g. NVDA
  date        the date of the price jump in the raw data (YYYY-MM-DD); +/- 3 days is fine
  factor      shares after / shares before: 10 for a 10-for-1 split, 0.1 for a 1-for-10 reverse split
  note        free text

Prices before the date are divided by the factor in every tokenized/perp source
that shows the jump. A row here replaces any automatic detection within 3 days.
Automatic detections are listed in data/reports/splits_applied.csv.
