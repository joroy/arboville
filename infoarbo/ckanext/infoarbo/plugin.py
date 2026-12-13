import ckan.plugins as plugins
import ckan.plugins.toolkit as toolkit

from .views import creer_routes


class InfoArboPlugin(plugins.SingletonPlugin):
    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IBlueprint)

    def update_config(self, config):
        toolkit.add_template_directory(config, "templates")

    def get_blueprint(self):
        def dossiers():
            return {
                "resultats": toolkit.config.get("ckanext.infoarbo.result_dir"),
                "donnees": toolkit.config.get("ckanext.infoarbo.data_dir"),
                "references": toolkit.config.get("ckanext.infoarbo.reference_dir"),
            }

        def rendu(gabarit, **contexte):
            return toolkit.render(gabarit, extra_vars=contexte)

        return creer_routes(dossiers, rendu=rendu, lien=toolkit.url_for, cadre="page.html")
