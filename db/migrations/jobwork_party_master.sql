-- Apply separately to the local jms_demo2 database when ready to enable GST saving.
CREATE TABLE IF NOT EXISTS jobwork_party_master (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    party_key VARCHAR(255) COLLATE utf8mb4_bin NOT NULL,
    party_name VARCHAR(200) NOT NULL,
    gstin CHAR(15) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uq_jobwork_party_key (party_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

