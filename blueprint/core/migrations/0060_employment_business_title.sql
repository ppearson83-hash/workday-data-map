-- INT-042 shared core, migration 0060: a worker's business title on the employment.
--
-- Before: the blueprint had job_profile.title (the title of the job) but nowhere for the title a worker shows on
-- their profile, so a migration from Workday dropped businessTitle (the stager listed it under cannot_map) and a
-- target such as Salesforce Contact.Title stayed empty.
--
-- After: employment.business_title holds it, at most 255 characters, null when Workday has none. It is in class
-- employment like the rest of the row, so whoever may read the employment row reads it, managers included. It is
-- plain work identity and carries no personal detail beyond that.
alter table employment add column business_title text check (char_length(business_title) <= 255);
comment on column employment.business_title is 'The title the worker shows on their profile. Null when none is recorded.';
