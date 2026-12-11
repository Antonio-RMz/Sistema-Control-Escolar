<?php
namespace local_icefirma\privacy;

defined('MOODLE_INTERNAL') || die();

/** El plugin no guarda datos personales. */
class provider implements \core_privacy\local\metadata\null_provider {
    public static function get_reason(): string {
        return 'privacy:metadata';
    }
}
