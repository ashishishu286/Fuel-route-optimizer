from django.db import models


class Station(models.Model):
    opis_id = models.PositiveIntegerField(primary_key=True)
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=160)
    city = models.CharField(max_length=80)
    state = models.CharField(max_length=2)
    price = models.DecimalField(max_digits=12, decimal_places=8)
    latitude = models.FloatField()
    longitude = models.FloatField()

    class Meta:
        indexes = [
            models.Index(fields=["longitude", "latitude"], name="station_bbox_idx")
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(price__gt=0), name="positive_price"
            )
        ]
