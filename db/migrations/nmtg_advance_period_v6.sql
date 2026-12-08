-- NMTG_ADVANCE_PERIOD_V6 -- RUN ON DEV jms_demo2 FIRST.
-- Keep SO delivery dates at the allocation level; do not modify Job Cards.
-- Safe to rerun: checks information_schema before adding the column.
-- Does not change existing allocation quantities, SOs, customer names or dates.
USE jms_demo2;

SET @nmtg_v6_date_exists := (
    SELECT COUNT(*)
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'dispatch_wo_so_allocations'
      AND COLUMN_NAME = 'delivery_date'
);

SET @nmtg_v6_date_ddl := IF(
    @nmtg_v6_date_exists = 0,
    'ALTER TABLE dispatch_wo_so_allocations ADD COLUMN delivery_date DATE NULL AFTER qty',
    'SELECT ''delivery_date column already exists'' AS result'
);
PREPARE nmtg_v6_date_stmt FROM @nmtg_v6_date_ddl;
EXECUTE nmtg_v6_date_stmt;
DEALLOCATE PREPARE nmtg_v6_date_stmt;

-- Legacy allocations are deliberately left undated instead of inventing
-- an SO delivery date. They remain editable in the Advance Plan filter.
SHOW COLUMNS FROM dispatch_wo_so_allocations LIKE 'delivery_date';
SELECT COUNT(*) AS legacy_allocations_needing_date
FROM dispatch_wo_so_allocations WHERE delivery_date IS NULL;
