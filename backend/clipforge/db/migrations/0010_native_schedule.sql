-- M9: let YouTube publish at the scheduled time (works with the PC off)
ALTER TABLE scheduled_posts ADD COLUMN native_schedule INTEGER NOT NULL DEFAULT 0;
