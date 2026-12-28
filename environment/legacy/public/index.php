<?php
declare(strict_types=1);

require __DIR__ . '/../src/bootstrap.php';

$method = $_SERVER['REQUEST_METHOD'];
$path = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) ?: '/';

try {
    if ($method === 'GET' && $path === '/health') {
        $orders = (int) db()->query('SELECT COUNT(*) FROM legacy_orders')->fetchColumn();
        $results = (int) db()->query('SELECT COUNT(*) FROM legacy_results')->fetchColumn();
        json_out(200, [
            'status' => 'ok',
            'php' => PHP_VERSION,
            'orders' => $orders,
            'results' => $results,
            'read_only' => legacy_read_only(),
        ]);
    }

    if ($method === 'GET' && $path === '/orders') {
        $rows = db()->query('SELECT order_no, patient_ref, created_at FROM legacy_orders ORDER BY order_no')->fetchAll();
        json_out(200, ['orders' => array_map('order_record', $rows)]);
    }

    if ($method === 'POST' && $path === '/orders') {
        if (legacy_read_only()) {
            json_out(409, ['error' => 'legacy_read_only']);
        }
        $body = body_json();
        $orderNo = (string) ($body['order_no'] ?? '');
        $patientRef = (string) ($body['patient_ref'] ?? '');
        $createdAt = (string) ($body['created_at'] ?? '');
        if ($orderNo === '' || $patientRef === '' || $createdAt === '') {
            json_out(422, ['error' => 'missing_fields']);
        }
        $stmt = db()->prepare('INSERT INTO legacy_orders (order_no, patient_ref, created_at) VALUES (?, ?, ?)');
        $stmt->execute([$orderNo, $patientRef, $createdAt]);
        json_out(201, ['order_no' => $orderNo, 'patient_ref' => $patientRef, 'created_at' => $createdAt]);
    }

    if ($method === 'GET' && ($path === '/export/orders' || $path === '/export/results')) {
        $stream = $path === '/export/orders' ? 'orders' : 'results';
        $after = (string) ($_GET['after'] ?? '');
        $limit = (int) ($_GET['limit'] ?? 50);
        if ($limit < 1) {
            $limit = 1;
        }
        if ($limit > 500) {
            $limit = 500;
        }
        $items = [];

        if ($stream === 'orders') {
            $stmt = db()->prepare('SELECT order_no, patient_ref, created_at FROM legacy_orders WHERE order_no > ? ORDER BY order_no LIMIT ' . $limit);
            $stmt->execute([$after]);
            foreach ($stmt->fetchAll() as $row) {
                $record = order_record($row);
                $items[] = ['key' => $record['order_no'], 'record' => $record, 'sha' => order_sha($record)];
            }
        } else {
            $afterId = $after === '' ? 0 : (int) $after;
            $stmt = db()->prepare('SELECT id, order_id, test_code, test_version, value, unit, status, result_version, released_at FROM legacy_results WHERE id > ? ORDER BY id LIMIT ' . $limit);
            $stmt->execute([$afterId]);
            foreach ($stmt->fetchAll() as $row) {
                $record = result_record($row);
                $items[] = ['key' => $record['id'], 'record' => $record, 'sha' => result_sha($record)];
            }
        }

        $nextAfter = count($items) > 0 ? $items[count($items) - 1]['key'] : null;
        json_out(200, ['items' => $items, 'next_after' => $nextAfter, 'done' => count($items) < $limit]);
    }

    if ($method === 'POST' && $path === '/admin/read_only') {
        $token = $_SERVER['HTTP_X_VIALARC_ADMIN'] ?? '';
        if (!hash_equals((string) getenv('LIS_ADMIN_TOKEN'), (string) $token)) {
            json_out(403, ['error' => 'forbidden']);
        }
        $body = body_json();
        $flag = ($body['read_only'] ?? false) === true ? '1' : '0';
        $stmt = db()->prepare("INSERT INTO legacy_meta (k, v) VALUES ('read_only', ?) ON DUPLICATE KEY UPDATE v = VALUES(v)");
        $stmt->execute([$flag]);
        json_out(200, ['read_only' => $flag === '1']);
    }

    json_out(404, ['error' => 'not_found']);
} catch (Throwable $e) {
    json_out(500, ['error' => 'legacy_error', 'detail' => $e->getMessage()]);
}
