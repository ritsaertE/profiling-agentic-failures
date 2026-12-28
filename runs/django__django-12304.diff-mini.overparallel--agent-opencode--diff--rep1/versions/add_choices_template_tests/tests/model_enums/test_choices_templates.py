from django.db import models
from django.template import Context, Engine
from django.test import SimpleTestCase


class YearInSchool(models.TextChoices):
    FRESHMAN = 'FR'
    SOPHOMORE = 'SO'


class Grade(models.IntegerChoices):
    LOW = 1
    HIGH = 2


class ChoicesTemplateTests(SimpleTestCase):
    def test_choices_in_templates(self):
        template = Engine().from_string(
            '{% if year == YearInSchool.FRESHMAN %}text{% endif %}'
            '{% if grade == Grade.HIGH %}int{% endif %}'
        )
        context = Context({
            'year': YearInSchool.FRESHMAN,
            'grade': Grade.HIGH,
            'YearInSchool': YearInSchool,
            'Grade': Grade,
        })
        self.assertEqual(template.render(context), 'textint')
