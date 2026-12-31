from flask import Flask
from flask_cors import CORS
from flasgger import Swagger
from app.routes.alumnos import alumnos_bp
from app.routes.grupos import grupos_bp
from app.routes.generaciones import generaciones_bp
from app.routes.frontend import frontend_bp
from app.routes.asistencias import asistencias_bp
from app.routes.docentes import docentes_bp
from app.routes.materias import materias_bp
from app.routes.planes_estudio import planes_estudio_bp
from app.routes.horarios import horarios_bp
from app.routes.cursos_extra import cursos_extra_bp
from app.routes.centros_trabajo import centros_trabajo_bp
from app.routes.tipos_periodo import tipos_periodo_bp
from app.routes.niveles_academicos import niveles_academicos_bp
from app.routes.calificaciones import calificaciones_bp
from app.routes.notificaciones import notificaciones_bp
from app.routes.personal import personal_bp
from app.routes.permisos_captura import permisos_captura_bp
from app.routes.reportes_indisciplina import reportes_indisciplina_bp
from app.routes.dashboard import dashboard_bp
from app.routes.usuarios import usuarios_bp
from app.routes.historial_alumnos import historial_alumnos_bp
from app.routes.online import online_bp
from app.routes.metricas import metricas_bp
from app.routes.reportes_generales import reportes_generales_bp
from app.routes.estado_cuenta import estado_cuenta_bp
from app.routes.certificados_inf import certificados_inf_bp
from app.routes.tickets import tickets_bp
from app.routes.perfil import perfil_bp
from app.routes.bitacora import bitacora_bp
from app.routes.institucion import institucion_bp
from app.routes.nomina_docentes import nomina_docentes_bp
from app.routes.seguridad_cuenta import seguridad_cuenta_bp
from app.utils.seguridad import registrar_token_api
from app.utils.bitacora import registrar_bitacora
import os


def create_app():
    app = Flask(__name__)

    # Inicializar Swagger UI
    Swagger(app)

    # Configuración de Flask
    app.json.sort_keys = False
    app.json.ensure_ascii = False

    # CORS: la API solo la consume Laravel (servidor a servidor). Solo se habilita para
    # orígenes explícitos en CORS_ORIGINS (separados por coma).
    origenes = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    if origenes:
        CORS(app, origins=origenes)

    # Token de servicio (X-API-Token) obligatorio si API_TOKEN está configurado
    registrar_token_api(app)

    # Bitácora de cambios: registra cada POST/PUT/PATCH/DELETE exitoso en tb_bitacora
    registrar_bitacora(app)

    # Registro de Blueprints
    app.register_blueprint(alumnos_bp)
    app.register_blueprint(grupos_bp)
    app.register_blueprint(generaciones_bp)
    app.register_blueprint(frontend_bp)
    app.register_blueprint(asistencias_bp)
    app.register_blueprint(docentes_bp)
    app.register_blueprint(materias_bp)
    app.register_blueprint(planes_estudio_bp)
    app.register_blueprint(horarios_bp)
    app.register_blueprint(cursos_extra_bp)
    app.register_blueprint(centros_trabajo_bp)
    app.register_blueprint(tipos_periodo_bp)
    app.register_blueprint(niveles_academicos_bp)
    app.register_blueprint(calificaciones_bp)
    app.register_blueprint(notificaciones_bp)
    app.register_blueprint(personal_bp)
    app.register_blueprint(permisos_captura_bp)
    app.register_blueprint(reportes_indisciplina_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(usuarios_bp)
    app.register_blueprint(historial_alumnos_bp)
    app.register_blueprint(online_bp)
    app.register_blueprint(metricas_bp)
    app.register_blueprint(reportes_generales_bp)
    app.register_blueprint(estado_cuenta_bp)
    app.register_blueprint(certificados_inf_bp)
    app.register_blueprint(tickets_bp)
    app.register_blueprint(perfil_bp)
    app.register_blueprint(bitacora_bp)
    app.register_blueprint(institucion_bp)
    app.register_blueprint(nomina_docentes_bp)
    app.register_blueprint(seguridad_cuenta_bp)

    # Iniciar programador de tareas diario (7:00 AM)
    from app.utils.scheduler import iniciar_scheduler
    iniciar_scheduler(app)

    return app


app = create_app()
if __name__ == "__main__":
    print("--- EJECUTANDO ESTE APP.PY ---")
    # Por defecto solo escucha en la misma máquina (Laravel llama a 127.0.0.1).
    # debug=True expone el depurador de Werkzeug (ejecución remota de código): solo con FLASK_DEBUG=1 en desarrollo.
    app.run(
        host=os.getenv("API_HOST", "127.0.0.1"),
        port=int(os.getenv("API_PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
    )
