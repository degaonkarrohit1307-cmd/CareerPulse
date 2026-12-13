def register_blueprints(app):
    from .applications import bp as applications_bp
    from .auth import bp as auth_bp
    from .dashboard import bp as dashboard_bp
    from .jobs import bp as jobs_bp
    from .matcher import bp as matcher_bp
    from .reports import bp as reports_bp
    from .settings import bp as settings_bp
    from .skills import bp as skills_bp

    for blueprint in (auth_bp, dashboard_bp, jobs_bp, skills_bp, matcher_bp, applications_bp, reports_bp, settings_bp):
        app.register_blueprint(blueprint)
