import os

from django.core.wsgi import get_wsgi_application
from django.urls import reverse

from planner.services.places import cities

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()

# Gunicorn --preload resolves the lazy URL configuration and builds the
# read-only lookup once, before forking either worker.
reverse("route")
cities()
