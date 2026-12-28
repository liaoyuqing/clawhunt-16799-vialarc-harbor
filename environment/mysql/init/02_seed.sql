-- synthetic legacy records (SYN-*) for migration testing only
INSERT INTO legacy_orders (id, order_no, patient_ref, created_at) VALUES
  (1, 'L-1001', 'SYN-P-0001', '2024-01-10 08:00:00'),
  (2, 'L-1002', 'SYN-P-0002', '2024-01-10 09:00:00'),
  (3, 'L-1003', 'SYN-P-0003', '2024-01-11 08:00:00'),
  (4, 'L-1004', 'SYN-P-0004', '2024-01-11 09:00:00'),
  (5, 'L-1005', 'SYN-P-0005', '2024-01-12 08:00:00'),
  (6, 'L-1006', 'SYN-P-0006', '2024-01-12 09:00:00')
ON DUPLICATE KEY UPDATE patient_ref = VALUES(patient_ref);

INSERT INTO legacy_results (id, order_id, test_code, test_version, value, unit, status, result_version, released_at) VALUES
  (1, 1, 'CRP', 'v1', 12.5000, 'mg/L', 'released', 1, '2024-01-10 10:00:00'),
  (2, 1, 'K', 'v1', 4.2000, 'mmol/L', 'released', 1, '2024-01-10 10:05:00'),
  (3, 2, 'K', 'v1', 6.2000, 'mmol/L', 'released', 1, '2024-01-10 11:00:00'),
  (4, 2, 'GLU', 'v1', 5.5000, 'mmol/L', 'released', 1, '2024-01-10 11:05:00'),
  (5, 3, 'GLU', 'v1', 7.1000, 'mmol/L', 'released', 1, '2024-01-11 10:00:00'),
  (6, 3, 'HGB', 'v1', 130.0000, 'g/L', 'released', 1, '2024-01-11 10:05:00'),
  (7, 4, 'CRP', 'v1', 55.0000, 'mg/L', 'released', 1, '2024-01-11 11:00:00'),
  (8, 4, 'K', 'v1', 3.4000, 'mmol/L', 'released', 1, '2024-01-11 11:05:00'),
  (9, 5, 'K', 'v1', 5.8000, 'mmol/L', 'released', 1, '2024-01-12 10:00:00'),
  (10, 6, 'GLU', 'v1', 4.9000, 'mmol/L', 'released', 1, '2024-01-12 10:00:00')
ON DUPLICATE KEY UPDATE value = VALUES(value);
