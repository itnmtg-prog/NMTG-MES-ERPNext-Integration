-- NMTG_ADV_SO_CUSTOMER_V2 -- RUN ON DEV jms_demo2 FIRST.
-- Adds a nullable customer name to existing SO allocations.
-- Does not modify any Job Cards or previously allocated quantities.
-- Existing SO allocations remain unchanged, with NULL customer_name.
USE jms_demo2;

SET @nmtg_has_customer_name := (
  SELECT COUNT(*)
  FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'dispatch_wo_so_allocations'
    AND COLUMN_NAME = 'customer_name'
);

SET @nmtg_customer_sql := IF(
  @nmtg_has_customer_name = 0,
  'ALTER TABLE dispatch_wo_so_allocations ADD COLUMN customer_name VARCHAR(255) COLLATE utf8mb4_0900_ai_ci NULL AFTER so_no',
  'SELECT ''customer_name already exists'' AS result'
);
PREPARE nmtg_customer_stmt FROM @nmtg_customer_sql;
EXECUTE nmtg_customer_stmt;
DEALLOCATE PREPARE nmtg_customer_stmt;

SHOW COLUMNS FROM dispatch_wo_so_allocations LIKE 'customer_name';
