-- NMTG_ADV_SO_ALLOC_V1 -- RUN ON DEV, THEN SERVER AFTER REVIEW
-- Planning reservations only. Does not modify job_cards or job_card_items.
CREATE TABLE IF NOT EXISTS dispatch_wo_so_allocations (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  fg_item_id BIGINT NOT NULL,
  so_no VARCHAR(64) COLLATE utf8mb4_0900_ai_ci NOT NULL,
  qty INT UNSIGNED NOT NULL,
  assigned_by VARCHAR(255) DEFAULT NULL,
  assigned_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_nmtg_fg_so (fg_item_id, so_no),
  KEY ix_nmtg_fg (fg_item_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
