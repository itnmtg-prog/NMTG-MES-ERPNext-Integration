-- Additive. Active reservations keep their existing tables and constraints.
-- The immutable event stores the complete historical reservation and source link
-- before a cancellation removes their active projections.
CREATE TABLE IF NOT EXISTS dispatch_so_assignment_changes (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    allocation_id BIGINT UNSIGNED NOT NULL,
    fg_item_id BIGINT UNSIGNED NOT NULL,
    work_order_no VARCHAR(64) NOT NULL,
    operation ENUM('transfer','cancel') NOT NULL,
    request_id CHAR(36) CHARACTER SET ascii NOT NULL,
    request_hash CHAR(64) CHARACTER SET ascii NOT NULL,
    changed_by_user_id INT NOT NULL,
    changed_by VARCHAR(255) NOT NULL,
    reason VARCHAR(160) NOT NULL,
    remarks VARCHAR(600) NOT NULL,
    before_assignment JSON NOT NULL,
    after_assignment JSON NULL,
    result JSON NOT NULL,
    changed_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    UNIQUE KEY uq_dispatch_assignment_change_request (request_id),
    KEY ix_dispatch_assignment_change_allocation (allocation_id,id),
    KEY ix_dispatch_assignment_change_wo (work_order_no,id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
