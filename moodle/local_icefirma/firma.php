<?php
// Regresa el id del usuario con sesión iniciada firmado con HMAC-SHA256, para que la API de ICE
// sepa que la petición la hace ese alumno y no alguien que cambió el id en la URL.
//
// El secreto se captura en Administración del sitio > Extensiones > Extensiones locales >
// "ICE: firma para widgets del alumno" (o en config.php: $CFG->ice_widget_secret = '...';)
// y debe ser el mismo que MOODLE_WIDGET_SECRET en el .env de la API.

define('AJAX_SCRIPT', true);

require(__DIR__ . '/../../config.php');

require_login(null, false);

header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

// Ajuste del plugin (Administración del sitio); si no está, se acepta $CFG->ice_widget_secret de config.php
$secreto = trim((string)get_config('local_icefirma', 'secreto'));
if ($secreto === '' && isset($CFG->ice_widget_secret)) {
    $secreto = trim((string)$CFG->ice_widget_secret);
}
if (isguestuser() || $secreto === '') {
    http_response_code(403);
    echo json_encode(['success' => false]);
    exit;
}

$uid = (int)$USER->id;
$exp = time() + 600; // 10 minutos

echo json_encode([
    'success' => true,
    'uid'     => $uid,
    'exp'     => $exp,
    'firma'   => hash_hmac('sha256', $uid . '.' . $exp, $secreto),
]);
