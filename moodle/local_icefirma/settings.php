<?php
// Administración del sitio > Extensiones > Extensiones locales > ICE: firma para widgets del alumno

defined('MOODLE_INTERNAL') || die();

if ($hassiteconfig) {
    $settings = new admin_settingpage('local_icefirma', get_string('pluginname', 'local_icefirma'));
    $settings->add(new admin_setting_configpasswordunmask(
        'local_icefirma/secreto',
        get_string('secreto', 'local_icefirma'),
        get_string('secreto_desc', 'local_icefirma'),
        ''
    ));
    $ADMIN->add('localplugins', $settings);
}
