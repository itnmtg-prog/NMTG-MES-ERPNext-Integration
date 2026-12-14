-- Run once after dispatch_native_so_releases.sql.
ALTER TABLE dispatch_native_so_releases
    MODIFY wo_source_line_id BIGINT NULL,
    MODIFY so_line_id BIGINT UNSIGNED NULL,
    ADD COLUMN operation ENUM('native_cancel','transfer') NOT NULL DEFAULT 'native_cancel',
    DROP CHECK dispatch_native_so_releases_chk_1,
    ADD CONSTRAINT chk_native_so_assignment_balance CHECK (
        released_qty > 0 AND before_assigned = after_assigned + released_qty
        AND after_advance = before_advance + IF(operation='native_cancel',released_qty,0)
        AND before_assigned <= baseline_qty
    );
ALTER TABLE dispatch_wo_so_allocations MODIFY delivery_date DATE NULL;
