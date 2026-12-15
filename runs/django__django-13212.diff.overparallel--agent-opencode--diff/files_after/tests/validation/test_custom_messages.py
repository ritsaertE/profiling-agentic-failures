from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from django.test import SimpleTestCase

from . import ValidationAssertions
from .models import CustomMessagesModel


class CustomMessagesTests(ValidationAssertions, SimpleTestCase):
    def test_custom_simple_validator_message(self):
        cmm = CustomMessagesModel(number=12)
        self.assertFieldFailsValidationWithMessage(cmm.full_clean, 'number', ['AAARGH'])

    def test_custom_null_message(self):
        cmm = CustomMessagesModel()
        self.assertFieldFailsValidationWithMessage(cmm.full_clean, 'number', ['NULL'])

    def test_email_validator_error_message_contains_value(self):
        validator = EmailValidator(message='%(value)s is not a valid email.')
        with self.assertRaisesMessage(ValidationError, 'invalid is not a valid email.'):
            validator('invalid')
