-- Optional future migration. Apply after jobwork_party_master.sql when history is implemented.
CREATE TABLE IF NOT EXISTS jobwork_challan_header (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    party_id BIGINT UNSIGNED NOT NULL,
    party_name VARCHAR(200) NOT NULL,
    party_address TEXT NOT NULL,
    original_challan_no VARCHAR(64) NOT NULL,
    challan_date DATE NOT NULL,
    processing_type VARCHAR(200) NOT NULL,
    gstin CHAR(15) CHARACTER SET ascii COLLATE ascii_bin DEFAULT NULL,
    source_filename VARCHAR(255) DEFAULT NULL,
    source_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin DEFAULT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_jobwork_party_challan (party_id, original_challan_no, challan_date),
    CONSTRAINT fk_jobwork_header_party FOREIGN KEY (party_id) REFERENCES jobwork_party_master (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS jobwork_challan_items (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    header_id BIGINT UNSIGNED NOT NULL,
    item_code VARCHAR(64) DEFAULT NULL,
    mtc_no VARCHAR(250) NOT NULL,
    model_size VARCHAR(250) DEFAULT NULL,
    part VARCHAR(250) DEFAULT NULL,
    material VARCHAR(250) DEFAULT NULL,
    forging_size VARCHAR(250) DEFAULT NULL,
    qty DECIMAL(15,3) NOT NULL,
    weight VARCHAR(250) DEFAULT NULL,
    jobcard_no VARCHAR(22) NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_jobwork_header_jobcard (header_id, jobcard_no),
    CONSTRAINT fk_jobwork_item_header FOREIGN KEY (header_id) REFERENCES jobwork_challan_header (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

