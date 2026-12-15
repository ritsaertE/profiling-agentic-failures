from django.db.models import CheckConstraint, Q, UniqueConstraint
from django.test import SimpleTestCase


class ConstraintViolationErrorCodeTests(SimpleTestCase):
    def test_check_constraint_deconstruct_violation_error_code(self):
        constraint = CheckConstraint(
            check=Q(price__gt=0),
            name="price_gt_0",
            violation_error_code="price_too_low",
            violation_error_message="Price too low",
        )
        _, _, kwargs = constraint.deconstruct()
        self.assertIn("violation_error_code", kwargs)
        self.assertEqual(kwargs["violation_error_code"], "price_too_low")
        self.assertIn("violation_error_message", kwargs)
        self.assertEqual(kwargs["violation_error_message"], "Price too low")

    def test_unique_constraint_deconstruct_violation_error_code(self):
        constraint = UniqueConstraint(
            fields=["username"],
            name="unique_username",
            violation_error_code="duplicate_username",
        )
        _, _, kwargs = constraint.deconstruct()
        self.assertEqual(kwargs["violation_error_code"], "duplicate_username")

    def test_default_violation_error_code_omitted(self):
        constraint = CheckConstraint(check=Q(price__gt=0), name="price_gt_0")
        _, _, kwargs = constraint.deconstruct()
        self.assertNotIn("violation_error_code", kwargs)
