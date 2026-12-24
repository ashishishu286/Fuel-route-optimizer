from rest_framework import serializers

from .services.places import resolve


class RouteSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=120)
    finish = serializers.CharField(max_length=120)

    def validate(self, attrs):
        places, errors = {}, {}
        for field in ("start", "finish"):
            try:
                places[field] = resolve(attrs[field])
            except ValueError as exc:
                errors[field] = str(exc)
        if errors:
            raise serializers.ValidationError(errors)
        if places["start"].coords == places["finish"].coords:
            raise serializers.ValidationError(
                {"finish": "Choose a different finish location."}
            )
        return places
