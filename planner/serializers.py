from decimal import Decimal

from rest_framework import serializers

from .services.places import resolve


class RouteSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=120)
    finish = serializers.CharField(max_length=120)
    optimization = serializers.ChoiceField(
        choices=("cheapest", "balanced"), default="cheapest"
    )
    max_extra_cost = serializers.DecimalField(
        max_digits=6,
        decimal_places=2,
        min_value=Decimal("0"),
        max_value=Decimal("1000"),
        default=Decimal("3.00"),
    )
    range_miles = serializers.IntegerField(min_value=50, max_value=1500, default=500)
    mpg = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("1"),
        max_value=Decimal("100"),
        default=Decimal("10.00"),
    )

    def validate(self, attrs):
        """Turn the two strings into Place objects before planning. Report both errors together."""
        errors = {}
        for field in ("start", "finish"):
            try:
                attrs[field] = resolve(attrs[field])
            except ValueError as exc:
                errors[field] = str(exc)
        # Reject misspelled options instead of silently falling back to defaults.
        for field in self.initial_data.keys() - self.fields.keys():
            errors[field] = "Unknown field."
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
