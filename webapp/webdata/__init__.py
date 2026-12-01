from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from webdata.config import Config
db = SQLAlchemy()
migrate = Migrate()

def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config:
        app.config.update(config)

    db.init_app(app)
    migrate.init_app(app, db)

    from webdata.main.routes import main 
    from webdata.summary_bandwith.routes import summary_bandwith
    from webdata.ip_allocation.routes import ip_allocation as ip_allocation_bp
    app.register_blueprint(main, url_prefix="/")
    
    from webdata.summary_bandwith_2.routes import summary_bandwith_2
    app.register_blueprint(summary_bandwith_2, url_prefix="/summary_bandwith_2")

    # Services
    app.register_blueprint(summary_bandwith, url_prefix="/summary_bandwith")
    # IP allocation service
    app.register_blueprint(ip_allocation_bp, url_prefix="/ip_allocation")
    # Rekap SPK Bulanan service & App Settings
    from webdata.spk_rekap.routes import spk_rekap as spk_rekap_bp
    app.register_blueprint(spk_rekap_bp, url_prefix="/spk_rekap")

    with app.app_context():
        from webdata.models import ensure_default_settings
        db.create_all()
        ensure_default_settings()

    @app.context_processor
    def inject_request():
        from flask import request
        return dict(request=request)
    
    @app.context_processor
    def inject_confi_name():
        from datetime import datetime
        from webdata.utils.spk_rekap_parser import INDONESIAN_MONTHS
        now = datetime.now()
        return dict(
            user_confi_name=app.config['USER'],
            spk_months=INDONESIAN_MONTHS,
            spk_current_month=INDONESIAN_MONTHS[now.month - 1],
            spk_current_year=now.year,
        )
    app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB
    return app
