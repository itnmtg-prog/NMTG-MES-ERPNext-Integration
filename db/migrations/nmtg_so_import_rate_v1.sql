-- NMTG_TWO_FILE_SO_IMPORT_V1: DEV jms_demo2 ONLY, back up database first.
-- Planning reservation rate; no mutation to job_cards, production or dispatch status.
-- Run once. If column already exists, this is a no-op.
USE jms_demo2;
SET @col_exists := (
 SELECT COUNT(*) FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA=DATABASE()
   AND TABLE_NAME='dispatch_wo_so_allocations'
   AND COLUMN_NAME='unit_rate'
);
SET @ddl := IF(@col_exists = 0,
 'ALTER TABLE dispatch_wo_so_allocations ADD COLUMN unit_rate DECIMAL(18,4) NULL AFTER delivery_date',
 'SELECT ''unit_rate already exists'' AS status');
PREPARE nmtg_stmt FROM @ddl;
EXECUTE nmtg_stmt;
DEALLOCATE PREPARE nmtg_stmt;
SHOW COLUMNS FROM dispatch_wo_so_allocations LIKE 'unit_rate';
