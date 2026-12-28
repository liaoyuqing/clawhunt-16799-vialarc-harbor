<?php
declare(strict_types=1);

function db(): PDO
{
    static $pdo = null;
    if ($pdo === null) {
        $dsn = getenv('LIS_DSN') ?: 'mysql:host=mysql;dbname=lis;charset=utf8mb4';
        $pdo = new PDO($dsn, getenv('LIS_DB_USER') ?: 'lis', getenv('LIS_DB_PASSWORD') ?: '', [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC,
            PDO::ATTR_EMULATE_PREPARES => false,
        ]);
    }
    return $pdo;
}

function legacy_read_only(): bool
{
    $v = db()->query("SELECT v FROM legacy_meta WHERE k = 'read_only'")->fetchColumn();
    return (string) $v === '1';
}

function json_out(int $status, array $payload): never
{
    http_response_code($status);
    header('Content-Type: application/json');
    echo json_encode($payload, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE);
    exit;
}

function body_json(): array
{
    $raw = file_get_contents('php://input');
    $decoded = json_decode($raw ?: '{}', true);
    return is_array($decoded) ? $decoded : [];
}

function order_record(array $r): array
{
    return [
        'order_no' => (string) $r['order_no'],
        'patient_ref' => (string) $r['patient_ref'],
        'created_at' => (string) $r['created_at'],
    ];
}

function order_sha(array $record): string
{
    return hash('sha256', implode('|', ['orders', $record['order_no'], $record['patient_ref'], $record['created_at']]));
}

function result_record(array $r): array
{
    return [
        'id' => (string) $r['id'],
        'order_id' => (string) $r['order_id'],
        'test_code' => (string) $r['test_code'],
        'test_version' => (string) $r['test_version'],
        'value' => (string) $r['value'],
        'unit' => (string) $r['unit'],
        'status' => (string) $r['status'],
        'result_version' => (string) $r['result_version'],
        'released_at' => (string) $r['released_at'],
    ];
}

function result_sha(array $record): string
{
    return hash('sha256', implode('|', [
        'results',
        $record['id'],
        $record['order_id'],
        $record['test_code'],
        $record['test_version'],
        $record['value'],
        $record['unit'],
        $record['status'],
        $record['result_version'],
        $record['released_at'],
    ]));
}
