import os

from django.core.wsgi import get_wsgi_application

from planner.services.places import cities

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# Gunicorn --preload builds the shared read-only lookup before forking workers.
cities()
